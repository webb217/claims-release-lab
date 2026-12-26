"""Check saved explanation evidence or expand an indexed case from a working release."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path

import duckdb

from v1_prepare import CACHE
from v2_release import read, write


def csv_rows(path):
    with path.open(encoding="utf8",newline="") as stream:
        return list(csv.DictReader(stream))


def json_lines(path):
    with path.open(encoding="utf8") as stream:
        return [json.loads(line) for line in stream]


def load_release(run, label):
    data = Path("experiments/v2/working")/run
    private = Path("private/v2")/run
    for row in csv_rows(data/"working_releases.csv"):
        if row["workload"]==label:
            return private/label[-1]/"releases"/row["release_id"]
    for row in csv_rows(data/"controls.csv"):
        if row["comparison"]==label:
            return private/label/"releases"/row["release_id"]
    raise ValueError("Choose a workload or comparison from this pilot")


def inspect_case(db, root, case, out):
    current = read(root/"release.json")
    prior = read(Path(current["prior_directory"])/"release.json") if current["prior_directory"] else None
    cases = json_lines(root/"cases.jsonl")
    evidence = next((c for c in cases if c["case_id"]==case),None)
    if not evidence:
        raise ValueError("Select an anchor from this release's case_index.csv")
    ledger = [row for row in json_lines(root/"ledger.jsonl") if row["case_id"]==case]
    source = {p["sha256"]:p for s in (prior,current) if s for p in s["loaded"]}
    q=db.execute("""SELECT * FROM read_parquet(?) WHERE AP_CNSPCN=from_hex(?) ORDER BY AP_MVM,source_row""",
        [[str(CACHE/sha/"rows.parquet") for sha in source],evidence["token_hex"]])
    fields=[c[0] for c in q.description]
    physical=[dict(zip(fields,[v.hex() if isinstance(v,bytes) else v for v in row])) for row in q.fetchall()]
    out.mkdir(parents=True,exist_ok=True)
    write(out/(case+".json"),{"before":prior,"after":current,"observations_all_fields":physical,
        "binary_display":"AP_CNSPCN and raw_record use reversible hexadecimal","case":evidence,"ledger":ledger,
        "control_dimensions":"The bits select old (0) or new (1) source, clock, configuration, in that order.",
        "observation_columns":["locator","production","processing","principal procedure","facility"],
        "facility_month_effect_columns":["facility","production","change in source rows","change in distinct tokens"]})


def facility(folder):
    return {(r["AP_CODUNI"],r["AP_CMP"]):(int(r["source_rows"]),int(r["distinct_tokens"]))
            for r in csv_rows(folder/"facility_month.csv")}


def audit_release(db, root):
    spec=read(root/"release.json")
    prior=Path(spec["prior_directory"]) if spec["prior_directory"] else None
    sources=spec["loaded"]+(read(prior/"release.json")["loaded"] if prior else [])
    prefixes={p["sha256"]:Path(p["file"]).stem+"-"+p["sha256"][:12] for p in sources}
    expected=Counter((direction,f"{prefixes[sha]}-{pos:06}",rank) for direction,sha,pos,rank in db.execute(
        "SELECT direction,file_sha256,source_row,occurrence FROM read_parquet(?)",[str(root/"changes.parquet")]).fetchall())
    ledger=json_lines(root/"ledger.jsonl")
    assert expected==Counter((r["direction"],r["row"],r["occurrence"]) for r in ledger)
    cases=json_lines(root/"cases.jsonl")
    populations = {}
    for side,folder in (("before",prior),("after",root)):
        populations[side]=set() if not folder else {v.hex() for v, in db.execute(
            "SELECT AP_CNSPCN FROM read_parquet(?)",[str(folder/"tokens.parquet")]).fetchall()}
    assert {c["token_hex"] for c in cases} == populations["before"]|populations["after"]
    row_deltas,token_deltas=Counter(),Counter()
    unresolved=[]
    for c in cases:
        assert c["controls"]["000"]["selected"]==(c["token_hex"] in populations["before"])
        assert c["controls"]["111"]["selected"]==(c["token_hex"] in populations["after"])
        for facility_id,month,rows,tokens in c["facility_month_effects"]:
            row_deltas[facility_id,month]+=rows
            token_deltas[facility_id,month]+=tokens
    before=facility(prior) if prior else {}
    after=facility(root)
    for key in set(before)|set(after)|set(row_deltas)|set(token_deltas):
        a,b=after.get(key,(0,0)),before.get(key,(0,0))
        assert (row_deltas[key],token_deltas[key])==(a[0]-b[0],a[1]-b[1])
    for r in ledger:
        if any(label.startswith("unresolved") for label in r["labels"]):
            unresolved.append({k:r[k] for k in ("case_id","row","direction","occurrence","labels")})
    assert len(unresolved)==spec["attribution"]["unresolved_occurrences"]
    return {"release":root.name,"cases":len(cases),"exact_ledger_rows":len(ledger),
            "facility_month_groups":len(set(before)|set(after)),"unresolved":unresolved}


def audit(db, run):
    public=Path("experiments/v2/working")/run
    private=Path("private/v2")/run
    labels=[r["workload"] for r in csv_rows(public/"working_releases.csv")]
    labels += [r["comparison"] for r in csv_rows(public/"controls.csv")]
    results={label:audit_release(db,load_release(run,label)) for label in labels}
    # Grade the hypothetical source-only and clock-only endpoint membership against
    # real independently evaluated controlled releases, for every joint case.
    joint=json_lines(load_release(run,"202310-A")/"cases.jsonl")
    for label,bits in (("source_only","100"),("clock_only","010")):
        path=load_release(run,label)/"tokens.parquet"
        tokens={v.hex() for v, in db.execute("SELECT AP_CNSPCN FROM read_parquet(?)",[str(path)]).fetchall()}
        assert all(c["controls"][bits]["selected"]==(c["token_hex"] in tokens) for c in joint)
    conf=load_release(run,"contract_only")/"records.parquet"
    canonical=load_release(run,"202309-B")/"records.parquet"
    for a,b in [(conf,canonical),(canonical,conf)]:
        assert db.execute("""SELECT count(*) FROM (SELECT * FROM read_parquet(?)
            EXCEPT ALL SELECT * FROM read_parquet(?))""",[str(a),str(b)]).fetchall()==[(0,)]
    # Check the full behavior groups without selecting a record for publication.
    by_case=defaultdict(set)
    for r in json_lines(load_release(run,"202312-A")/"ledger.jsonl"):
        by_case[r["case_id"]].update(r["labels"])
    for name,required in [("entry",{"new_matching_observation","threshold_entry","historical_scope_expansion"}),
                          ("exit",{"qualifying_month_expired","threshold_exit","historical_scope_contraction"})]:
        if not any(required <= labels for labels in by_case.values()):
            raise AssertionError(f"Coverage absent for December A {name}")
    missing={label:r["unresolved"] for label,r in results.items() if r["unresolved"]}
    write(private/"unresolved.json",missing)
    write(public/"audit.json",{"release_checks":{k:{f:v for f,v in r.items() if f!="unresolved"}
          for k,r in results.items()},"unresolved_occurrences":sum(map(len,missing.values())),
          "October_A_source_only_and_clock_only_membership_cases_checked":len(joint),
          "configuration_only_equals_September_B":True})
    print("Audited",len(results),"saved releases and controls.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",required=True)
    parser.add_argument("--release")
    parser.add_argument("--case")
    args=parser.parse_args()
    if bool(args.release)!=bool(args.case):
        parser.error("Use both --release and --case to inspect an anchor")
    with duckdb.connect() as connection:
        if args.case:
            target=Path("private/v2")/args.run/"inspection"/args.release
            inspect_case(connection,load_release(args.run,args.release),args.case,target)
            print(target/(args.case+".json"))
        else:
            audit(connection,args.run)
