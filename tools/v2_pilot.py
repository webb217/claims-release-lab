"""Run the 2023 paired working pilot. Each invocation preserves its own evidence."""
import csv
from datetime import datetime, timezone
import os
from pathlib import Path
import platform
from statistics import median
import tempfile
from uuid import uuid4

import duckdb

from v1_prepare import MANIFEST, digest, inventory
from v2_release import read, run_release, write


def save_rows(path, rows):
    with path.open("w",newline="",encoding="utf8") as output:
        keys = list(dict.fromkeys(k for row in rows for k in row))
        writer = csv.DictWriter(output,fieldnames=keys,lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def seed(root, previous):
    write(root/"current.json",{"directory":os.path.relpath(previous,root),
                               "receipt_sha256":digest(previous/"release.json")})


def check_repeat(receipt, expected):
    for key in ("loaded","config","month","counts","attribution","verification"):
        assert receipt[key] == expected[key], key
    # Compare stable evidence. Native Parquet and every physical witness have separately
    # passed both directions of the unchanged full reference and the Python change counter.
    for key in ("ledger.jsonl","cases.jsonl","case_index.csv","facility_month.csv"):
        assert receipt["hashes"][key] == expected["hashes"][key], key


def metrics(receipt, times):
    return {**times,**receipt["volume"],**receipt["counts"],"state_bytes":
            (Path(receipt["state_path"]).stat().st_size if receipt.get("state_path") else 0)}


def calculate(rows):
    groups = {}
    for row in rows:
        if row["repetition"] > 0:
            groups.setdefault(row["workload"],[]).append(row)
    summaries = []
    for workload,pairs in groups.items():
        entry = {"workload":workload}
        for method in ("full","incremental"):
            selected = [r for r in pairs if r["method"]==method]
            assert len(selected)==5 and {r["repetition"] for r in selected}==set(range(1,6))
            for field in ("retrieval_s","total_s","explanation_s","verify_s"):
                values = [r[field] for r in selected]
                for label, fn in (("median",median),("min",min),("max",max)):
                    entry[f"{method}_{field}_{label}"]=fn(values)
            for k in ("qualify_input_rows","reused_delivery_rows","newly_materialized_history_rows"):
                entry[f"{method}_{k}"]=selected[0][k]
        for k in ("retrieval_s","total_s"):
            entry[k+"_ratio"]=entry[f"incremental_{k}_median"]/entry[f"full_{k}_median"]
        summaries.append(entry)
    return summaries


def main():
    run_id = uuid4().hex[:10]
    private = Path("private/v2")/run_id
    public = Path("experiments/v2/working")/run_id
    private.mkdir(parents=True)
    public.mkdir(parents=True)
    print("Working pilot",run_id,flush=True)
    items = inventory()
    write(public/"identity.json",{"started_utc":datetime.now(timezone.utc).isoformat(),"run_id":run_id,
        "manifest_sha256":digest(MANIFEST),"python":platform.python_version(),"duckdb":duckdb.__version__,
        "platform":platform.platform(),"processor":platform.processor(),"logical_cpus":os.cpu_count(),"threads":2,
        "sha256":{str(p):digest(p) for p in map(Path,["tools/v2_pilot.py","tools/v2_release.py","tools/v2_explain.py",
        "tools/v1_release.py","tools/v1_prepare.py","tools/v1_verify.py","sql/v1_reference.sql",
        "configs/A.json","configs/B.json","experiments/v2/working/protocol.md"])}})
    states, canonical, build = {},{},[]
    for m in range(6,13):
        for contract in ("A","B"):
            location,times = run_release(private/contract,contract,f"2023-{m:02}",items)
            r = read(location/"release.json")
            states[m,contract] = location
            canonical[m,contract] = r
            r["state_path"]=str(location/"matching_months.parquet")
            build.append({"workload":f"2023{m:02}-{contract}","release_id":location.name,**metrics(r,times),
                          "unresolved":r["attribution"]["unresolved_occurrences"],**r["attribution"]["membership"]})
    save_rows(public/"working_releases.csv",build)
    static = [{"workload":f"2023{m:02}-{c}",**s["attribution"]["overlapping_label_counts"],
               "unresolved":s["attribution"]["unresolved_occurrences"],"exact_changed_occurrences":s["attribution"]["ledger_occurrences"]}
              for (m,c),s in canonical.items()]
    save_rows(public/"label_inventory.csv",static)
    # Fixed September predecessor for source-only, clock-only and contract-only comparisons.
    controls = []
    for label,clock,through,contract in (("source_only","2023-09","2023-10","A"),
               ("clock_only","2023-10","2023-09","A"),("contract_only","2023-09","2023-09","B")):
        root=private/label
        root.mkdir()
        seed(root,states[9,"A"])
        location,times=run_release(root,contract,clock,items,loaded_through=through)
        r=read(location/"release.json")
        controls.append({"comparison":label,"release_id":location.name,"reason":r["reason"],**times,**r["counts"],
                         **r["attribution"]["membership"],**r["attribution"]["overlapping_label_counts"],
                         "unresolved":r["attribution"]["unresolved_occurrences"]})
    save_rows(public/"controls.csv",controls)
    print("Fourteen working deliveries and three controlled comparisons verified.",flush=True)
    rows=[]
    for m in range(10,13):
        for contract in ("A","B"):
            workload=f"2023{m:02}-{contract}"
            old=states[m-1,contract]
            expected=canonical[m,contract]
            for rep in range(6):
                order=("full","incremental") if (rep+(contract=="B")+(m-10))%2==0 else ("incremental","full")
                for index,method in enumerate(order,1):
                    with tempfile.TemporaryDirectory(dir=private) as scratch:
                        root=Path(scratch)
                        seed(root,old)
                        location,times=run_release(root,contract,f"2023-{m:02}",items,mode=method)
                        actual=read(location/"release.json")
                        assert times["method"]==method and Path(actual["prior_directory"])==old
                        check_repeat(actual,expected)
                        if method=="incremental":
                            actual["state_path"]=str(location/"matching_months.parquet")
                        rows.append({"workload":workload,"repetition":rep,"order":index,"prior":old.name,
                                     **metrics(actual,times)})
                save_rows(public/"trials.csv",rows)
            print(workload,"warm-up and five pairs verified",flush=True)
    summary=calculate(rows)
    save_rows(public/"summary.csv",summary)
    result={"run_id":run_id,"working_releases":len(build),"controlled_transitions":len(controls),
            "timed_pairs":30,"warmup_pairs":6,"R":median(r["retrieval_s_ratio"] for r in summary),
            "total_ratio":median(r["total_s_ratio"] for r in summary),"completed_utc":datetime.now(timezone.utc).isoformat()}
    write(public/"result.json",result)
    print(result,flush=True)


if __name__=="__main__":
    main()
