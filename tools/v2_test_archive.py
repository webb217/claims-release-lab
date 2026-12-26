"""Independently check the original test's scoring, seal its artifacts, and index review cases."""
from collections import Counter
from pathlib import Path
from statistics import median

from j1_acquire import utc
from v1_prepare import digest
from v2_inspect import csv_rows, json_lines, load_release
from v2_pilot import save_rows
from v2_release import read,write
from v2_test import PILOT, PRIVATE, PUBLIC


def main():
    public=PUBLIC/"original"
    private=PRIVATE/"original"
    score=read(public/"score.json")
    trials=csv_rows(public/"trials.csv")
    releases=csv_rows(public/"releases.csv")
    assert len(trials)==72 and len(releases)==6
    ratios=[]
    totals=[]
    previous={c:load_release(PILOT,"202312-"+c).name for c in ("A","B")}
    for r in releases:
        label=r["workload"]
        c=label[-1]
        subset=[s for s in trials if s["workload"]==label]
        assert len(subset)==12 and {s["prior"] for s in subset}=={r["prior"]}=={previous[c]}
        previous[c]=r["release_id"]
        order=[]
        for rep in range(6):
            pair=sorted((s for s in subset if int(s["repetition"])==rep),key=lambda s:int(s["order"]))
            assert len(pair)==2 and {s["method"] for s in pair}=={"full","incremental"}
            methods=[s["method"] for s in pair]
            assert not order or order==methods[::-1]
            order=methods
            for s in pair:
                saved=private/"pairs"/label/f"{rep}{s['method'][0]}"/"releases"/s["release_id"]/"release.json"
                receipt=read(saved)
                for field in ("delivered_rows","qualified_tokens","added","removed"):
                    assert int(s[field])==receipt["counts"][field]==int(r[field])
                assert receipt["method"]==s["executed_method"] and Path(receipt["prior_directory"]).name==r["prior"]
        for key,output in (("retrieval_s",ratios),("total_s",totals)):
            by_method={method:median(float(s[key]) for s in subset if s["method"]==method and s["repetition"]!="0")
                       for method in ("incremental","full")}
            output.append(by_method["incremental"]/by_method["full"])
    assert median(ratios)==score["R"] and median(totals)==score["total_ratio"]
    # Checksum the original measurement evidence before building review aids.
    listing=[]
    for root in (private,public):
        for path in sorted(root.rglob("*")):
            if path.is_file() and "inspection" not in path.relative_to(root).parts:
                listing.append({"file":path.as_posix(),"bytes":path.stat().st_size,"sha256":digest(path)})
    index=PRIVATE/"original-archive.csv"
    if index.exists():
        old=csv_rows(index)
        assert [(r["file"],int(r["bytes"]),r["sha256"]) for r in old]==[(r["file"],r["bytes"],r["sha256"]) for r in listing]
    else:
        save_rows(index,listing)
    receipt=PUBLIC/"archive.json"
    if not receipt.exists():
        write(receipt,{"sealed_utc":utc(),"freeze_commit":score["freeze_commit"],"index":index.as_posix(),
            "index_sha256":digest(index),"files":len(listing),"bytes":sum(r["bytes"] for r in listing),
            "post_score_audit_sha256":digest(Path(__file__)),
            "original_public_artifacts":{r["file"]:r["sha256"] for r in listing if r["file"].startswith(public.as_posix()+"/")},
            "checked_pairs":30,"checked_trial_receipts":72})
    assert read(receipt)["index_sha256"]==digest(index)

    entries=[]
    details=[]
    unresolved=[]
    for r in releases:
        label=r["workload"]
        folder=private/label[-1]/"releases"/r["release_id"]
        rows=csv_rows(folder/"case_index.csv")
        for row in rows:
            entries.append({"workload":label,"release_id":folder.name,**row})
        flags=Counter()
        for case in json_lines(folder/"cases.jsonl"):
            if case["membership"] in ("entered","exited"):
                changes=case["minimal_sufficient_changes_to_membership"]
                flags["source_and_clock_joint"]+=changes==[["source","clock"]]
                flags["clock_alone_sufficient"]+=["clock"] in changes
                flags["source_alone_sufficient"]+=["source"] in changes
        for row in json_lines(folder/"ledger.jsonl"):
            if any(v.startswith("unresolved") for v in row["labels"]):
                unresolved.append({"workload":label,**row})
        details.append({"workload":label,"cases":len(rows),"changed_cases":sum(int(row["changed_occurrences"])>0 for row in rows),
                        "ledger_occurrences":sum(int(row["changed_occurrences"]) for row in rows),**flags})
    save_rows(PRIVATE/"original-case-index.csv",entries)
    write(PRIVATE/"original-unresolved.json",unresolved)
    save_rows(PUBLIC/"case_inventory.csv",details)
    print("Verified timing arithmetic and archived",len(listing),"files.")


if __name__=="__main__":
    main()
