"""Execute the preregistered V2 test, with immutable predecessors and retained evidence."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
from statistics import median
import tempfile
from time import perf_counter
import traceback
from uuid import uuid4

import duckdb

from j1_acquire import utc
from v1_prepare import CACHE, digest, inventory, prepare
from v2_inspect import audit_release, csv_rows, inspect_case, json_lines, load_release
from v2_pilot import calculate, check_repeat, metrics, save_rows, seed
from v2_release import copy_table, read, run_release, view, write
from v2_test_source import PINS, acquire, verified_plan


PILOT="de7e12a789"
PUBLIC=Path("experiments/v2/results")
PRIVATE=Path("private/v2test")


def seed_signature(folder):
    """Stable over Parquet serialization and release IDs, sensitive to native bytes and multiplicity."""
    fingerprints={}
    queries={"records":"file_sha256,source_row,hex(raw_record)",
             "tokens":"hex(AP_CNSPCN)","matching_months":"hex(AP_CNSPCN),AP_CMP"}
    with duckdb.connect() as db:
        for name,projection in queries.items():
            h=hashlib.sha256()
            for row in db.execute(f"SELECT {projection} FROM read_parquet(?) ORDER BY ALL",
                                  [str(folder/(name+".parquet"))]).fetchall():
                h.update(("|".join(map(str,row))+"\n").encode("ascii"))
            fingerprints[name]=h.hexdigest()
    return fingerprints


def reference(db, loaded, month, config):
    view(db,"source_rows",[str(CACHE/r["sha256"]/"rows.parquet") for r in loaded])
    db.execute("CREATE OR REPLACE TEMP TABLE reference_request AS SELECT ?::DATE analytical_month, ?::INT minimum_months",
               [month+"-01",config["minimum_distinct_production_months"]])
    db.execute("CREATE OR REPLACE TEMP TABLE reference_basket AS SELECT unnest(?) code",[config["procedure_codes"]])
    db.execute(Path("sql/v1_reference.sql").read_text(encoding="utf8"))


def grade(folder, grade_dir):
    grade_dir.mkdir(parents=True)
    receipt=read(folder/"release.json")
    old=read(Path(receipt["prior_directory"])/"release.json")
    r=receipt
    with duckdb.connect() as db:
        db.execute("SET threads=2")
        reference(db,r["loaded"],r["month"],r["config"])
        db.execute("""CREATE TEMP VIEW expected_records AS SELECT s.* FROM source_rows s
                      JOIN reference_records USING(file_sha256,source_row)""")
        results={}
        for product,expected in (("records","expected_records"),("tokens","reference_tokens")):
            view(db,"delivered",str(folder/(product+".parquet")))
            copy_table(db,"SELECT * FROM "+expected,grade_dir/("reference_"+product+".parquet"))
            for reason,left,right in (("missing",expected,"delivered"),("extra","delivered",expected)):
                sql=f"SELECT * FROM {left} EXCEPT ALL SELECT * FROM {right}"
                count=db.execute("SELECT count(*) FROM ("+sql+")").fetchall()[0][0]
                results[product+"_"+reason]=count
                if count:
                    copy_table(db,sql,grade_dir/(product+"_"+reason+".parquet"))
        details=audit_release(db,folder)
        unresolved=details.pop("unresolved")
        write(grade_dir/"unresolved.json",unresolved)
        results.update(details,unresolved_count=len(unresolved))
        cases=json_lines(folder/"cases.jsonl")
        for tag,files,clock in (("100",r["loaded"],old["month"]),("010",old["loaded"],r["month"])):
            reference(db,files,clock,r["config"])
            tokens={t.hex() for t, in db.execute("SELECT AP_CNSPCN FROM reference_tokens").fetchall()}
            results["control_"+tag+"_membership_mismatches"]=sum(
                (c["token_hex"] in tokens)!=c["controls"][tag]["selected"] for c in cases)
        write(grade_dir/"comparison.json",results)
        assert not any(results[k] for k in ("records_missing","records_extra","tokens_missing","tokens_extra",
                                            "control_100_membership_mismatches","control_010_membership_mismatches"))
        return results


class InterruptedPublication(Exception):
    pass


def reliability(root, previous, current, contract, month, items):
    # Probe the two boundary cases outside the timed comparison, using real saved states.
    def stop(folder):
        if not (folder/"release.json").is_file():
            raise AssertionError("Incomplete injection point")
        raise InterruptedPublication()
    probe=root/"interrupt"
    probe.mkdir(parents=True)
    seed(probe,previous)
    pointer=(probe/"current.json").read_bytes()
    previous_receipt=digest(previous/"release.json")
    try:
        run_release(probe,contract,month,items,before_publish=stop)
    except InterruptedPublication:
        pass
    else:
        raise AssertionError("Pre-publication injection was not reached")
    assert (probe/"current.json").read_bytes()==pointer and digest(previous/"release.json")==previous_receipt
    for file,h in read(previous/"release.json")["hashes"].items():
        assert digest(previous/file)==h
    repeat=root/"repeat"
    repeat.mkdir()
    seed(repeat,current)
    pointer=(repeat/"current.json").read_bytes()
    same,times=run_release(repeat,contract,month,items)
    assert same==current and times["method"]=="idempotent" and (repeat/"current.json").read_bytes()==pointer
    return {"repeat_method":times["method"],"same_release":same.name,"interrupted_pointer_preserved":True,
            "all_predecessor_products_intact":True}


def benchmark(roots, public, items, jobs):
    trials=[]
    for step,(month,contract,previous,current) in enumerate(jobs):
        expected=read(current/"release.json")
        label=month.replace("-","")+"-"+contract
        for rep in range(6):
            reverse=(rep+int(contract=="B")+step//2)%2
            order=("incremental","full") if reverse else ("full","incremental")
            for index,method in enumerate(order,1):
                root=roots/label/f"{rep}{method[0]}"
                root.mkdir(parents=True)
                seed(root,previous)
                location,times=run_release(root,contract,month,items,mode=method)
                receipt=read(location/"release.json")
                check_repeat(receipt,expected)
                allowed={"full"} if method=="full" else {"incremental","fallback"}
                assert times["method"] in allowed and Path(receipt["prior_directory"])==previous
                if method=="incremental":
                    receipt["state_path"]=str(location/"matching_months.parquet")
                trials.append({"workload":label,"repetition":rep,"order":index,"prior":previous.name,
                    "release_id":location.name,**metrics(receipt,times),"method":method,
                    "executed_method":times["method"],"path_reason":receipt["reason"]})
                save_rows(public/"trials.csv",trials)
        print(label,"one warm-up and five timed pairs checked",flush=True)
    return calculate(trials)


def main_test(plan, commit, replay):
    label="original" if not replay else "replay-"+uuid4().hex[:8]
    public=PUBLIC/label
    private=PRIVATE/label
    inputs=read(PINS)
    if [{k:p[k] for k in item} for p,item in zip(inputs,plan["test_inventory"],strict=True)]!=plan["test_inventory"]:
        raise ValueError("Source pins differ from frozen inventory")
    items=inventory()+inputs
    for p in items:
        if digest(p["local_path"])!=p["sha256"]:
            raise ValueError("Missing or changed pinned source "+p["file"])
    seeds={c:load_release(PILOT,"202312-"+c).resolve() for c in ("A","B")}
    for c,folder in seeds.items():
        if replay and not (folder/"release.json").exists():
            folder,_=run_release(private/("seed-"+c),c,"2023-12",inventory())
            seeds[c]=folder
        elif digest(folder/"release.json")!=plan["seeds"][c]["receipt_sha256"]:
            raise ValueError("December predecessor receipt differs from freeze")
        assert seed_signature(folder)==plan["seeds"][c]["logical_sha256"]
        for file,h in read(folder/"release.json")["hashes"].items():
            assert digest(folder/file)==h
    public.mkdir(parents=True,exist_ok=False)
    private.mkdir(parents=True,exist_ok=replay)
    write(public/"start.json",{"designation":label,"freeze_commit":commit,"started_utc":utc(),
        "source_pins_sha256":digest(PINS),"python":platform.python_version(),"duckdb":duckdb.__version__,
        "platform":platform.platform(),"processor":platform.processor(),"logical_cpus":os.cpu_count(),"threads":2})
    try:
        t=perf_counter()
        prep=[prepare(item) for item in items]
        write(public/"preparation.json",{"wall_s":perf_counter()-t,
            "partitions":[{k:r[k] for k in ("file","file_sha256","rows","token_status","parquet_sha256",
                "dbf_crc32","decode_and_integrity_s","canonical_write_s","raw_reconciliation_s")} for r in prep]})
        previous=seeds.copy()
        for c in previous:
            (private/c).mkdir()
            seed(private/c,previous[c])
        jobs=[]
        retained=[]
        results=[]
        for month in plan["test_months"]:
            for contract in ("A","B"):
                tag=month.replace("-","")+"-"+contract
                old=previous[contract]
                folder,times=run_release(private/contract,contract,month,items)
                s=read(folder/"release.json")
                assert times["method"] in ("incremental","fallback") and not s["missing_files"]
                evidence=private/"checks"/tag
                checks=grade(folder,evidence)
                safe=reliability(evidence,old,folder,contract,month,items)
                s["state_path"]=str(folder/"matching_months.parquet")
                retained.append({"workload":tag,"prior":old.name,"release_id":folder.name,**metrics(s,times),
                    **s["attribution"]["membership"],"unresolved":s["attribution"]["unresolved_occurrences"]})
                results.append({"workload":tag,**checks,**safe,"verified":s["verification"],
                                "overlapping_static_labels":s["attribution"]["overlapping_label_counts"]})
                save_rows(public/"releases.csv",retained)
                write(public/"checks.json",results)
                jobs.append((month,contract,old,folder))
                previous[contract]=folder
                print(tag,"reference, ledger, controls, repeat and interruption verified",flush=True)
        summary=benchmark(private/"pairs",public,items,jobs)
        save_rows(public/"summary.csv",summary)
        R=median(r["retrieval_s_ratio"] for r in summary)
        total=median(r["total_s_ratio"] for r in summary)
        bounds=plan["criteria"]
        write(public/"score.json",{"freeze_commit":commit,"designation":label,"scored_utc":utc(),"R":R,
            "total_ratio":total,"within_forecast":bounds["forecast"][0]<=R<=bounds["forecast"][1],
            "retrieval_pass":R<=bounds["max_R"],"total_pass":total<=bounds["max_total"],
            "exact_parity":True,"reliability_pass":True,"manual_state_repairs":0,
            "fallbacks":sum(r["method"]=="fallback" for r in retained),
            "all_adoption_criteria_met":R<=bounds["max_R"] and total<=bounds["max_total"]})
        print("Scored",label, "R",R,"total",total,flush=True)
    except BaseException as error:
        write(public/"failure.json",{"utc":utc(),"type":type(error).__name__,"freeze_commit":commit,
                                    "detail":"See preserved private failure log and release artifacts"})
        (private/"failure.txt").write_text(traceback.format_exc(),encoding="utf8")
        raise


def working_check():
    items=inventory()
    prev=load_release(PILOT,"202311-A").resolve()
    current=load_release(PILOT,"202312-A").resolve()
    PRIVATE.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=PRIVATE) as scratch:
        root=Path(scratch)
        grade(current,root/"check")
        reliability(root,prev,current,"A","2023-12",items)
        for method in ("full","incremental"):
            target=root/method
            target.mkdir()
            seed(target,prev)
            saved,times=run_release(target,"A","2023-12",items,mode=method)
            assert times["method"]==method
            check_repeat(read(saved/"release.json"),read(current/"release.json"))
    print("Working-only preflight passed on both December A paths and their actual predecessor.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze",help="Verified Git checkpoint")
    parser.add_argument("--working-check",action="store_true")
    parser.add_argument("--acquire",action="store_true")
    parser.add_argument("--replay",action="store_true",help="New labeled reproduction, preserves original")
    parser.add_argument("--case",nargs=2,metavar=("WORKLOAD","ANCHOR"),help="Expand a retained original case after scoring")
    args=parser.parse_args()
    if not __debug__:
        parser.error("Assertions must be enabled")
    if args.working_check:
        working_check()
    elif args.freeze:
        plan,commit=verified_plan(args.freeze)
        if args.acquire:
            acquire(plan)
        elif args.case:
            if not (PUBLIC/"original/score.json").is_file():
                parser.error("Case expansion requires the archived score")
            workload,anchor=args.case
            entry=next(r for r in csv_rows(PUBLIC/"original/releases.csv") if r["workload"]==workload)
            folder=PRIVATE/"original"/workload[-1]/"releases"/entry["release_id"]
            with duckdb.connect() as db:
                out=PRIVATE/"original/inspection"/workload
                inspect_case(db,folder,anchor,out)
                print(out/(anchor+".json"))
        else:
            main_test(plan,commit,args.replay)
    else:
        parser.error("Supply --freeze or use --working-check for working data only")
