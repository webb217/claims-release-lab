"""Compare two completed V1 working-data runs and save aggregate measurements."""
import argparse
import csv
import json
from pathlib import Path

import duckdb

from v1_inspect import open_evidence
from v1_prepare import CACHE, digest, inventory
from v1_release import RUNS


def save_csv(path, rows):
    with path.open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def measure(db, first, second, dest):
    runs = [first, second]
    metadata = [json.loads((run / "complete.json").read_text()) for run in runs]
    assert first != second
    for key in ("code_sha256", "manifest_sha256"):
        assert metadata[0][key] == metadata[1][key]
    measurements = []
    for m in range(6,13):
        for name in ("A", "B"):
            tag = f"2023{m:02}-{name}"
            dirs = [run / tag for run in runs]
            specs = [json.loads((d / "release.json").read_text()) for d in dirs]
            for key in ("counts", "coverage", "loaded", "config_sha256", "workload", "verification"):
                assert specs[0][key] == specs[1][key]
            for product in ("records", "tokens", "changes"):
                paths = [str(d / (product+".parquet")) for d in dirs]
                for left, right in (paths, paths[::-1]):
                    assert db.execute("""SELECT count(*) FROM (
                        SELECT * FROM read_parquet(?) EXCEPT ALL SELECT * FROM read_parquet(?))""",
                        [left, right]).fetchall() == [(0,)]
                if name == "B" and product != "changes":
                    a = first / tag.replace("-B", "-A") / (product+".parquet")
                    assert db.execute("""SELECT count(*) FROM (SELECT * FROM read_parquet(?)
                        EXCEPT ALL SELECT * FROM read_parquet(?))""", [paths[0], str(a)]).fetchall() == [(0,)]
            for filename in ("report.html","facility_month.csv"):
                assert digest(dirs[0] / filename) == digest(dirs[1] / filename)
            for run, s, folder in zip(runs, specs, dirs):
                c = s["counts"]
                v = s["verification"]
                assert v["prior_delivered_rows"] + c["added"] - c["removed"] == c["delivered_rows"]
                if m > 6:
                    prior = json.loads((run / f"2023{m-1:02}-{name}" / "release.json").read_text())
                    assert (v["previous_release"],v["prior_delivered_rows"],v["prior_delivered_tokens"]) == (
                        f"2023{m-1:02}-{name}",prior["counts"]["delivered_rows"],prior["counts"]["qualified_tokens"])
                measurements.append({"run":run.name,"release":tag,"partitions":len(s["loaded"]),
                    **s["workload"], **c, **{k:v[k] for k in ("prior_delivered_tokens",
                    "prior_tokens_with_identical_delivered_history","prior_delivered_rows","unchanged_prior_occurrences")},
                    "record_parquet_bytes":s["output_bytes"]["records.parquet"],
                    "customer_artifact_bytes":sum(s["output_bytes"].values()),
                    "receipt_bytes":(folder / "release.json").stat().st_size,
                    **{k+"_s":round(value,6) for k,value in s["timings_s"].items()}})
    save_csv(dest / "releases.csv", measurements)
    items = inventory()
    open_evidence(db, items)
    stats = []
    for item in items:
        rec = json.loads((CACHE / item["sha256"] / "receipt.json").read_text())
        native = db.execute("""SELECT count(*),count(DISTINCT AP_CNSPCN) FILTER
            (WHERE active AND token_status='usable'),count_if(token_status!='usable'),count_if(NOT active),
            count(*)-count(DISTINCT raw_record), count_if(AP_CMP < AP_MVM),
            count_if(AP_MVM != replace(period,'-','')),count_if(NOT regexp_full_match(AP_CMP,'[0-9]{4}(0[1-9]|1[012])'))
            FROM observations WHERE file_sha256=?""",[item["sha256"]]).fetchall()[0]
        assert native[0] == rec["rows"]
        stats.append({"period":item["period"],"file":item["file"],"sha256":item["sha256"],"dbc_bytes":item["bytes"],
            **dict(zip(("rows","usable_tokens","unusable_rows","inactive_rows","excess_equal_native_rows",
                        "earlier_AP_CMP","AP_MVM_file_mismatch","malformed_AP_CMP"),native)),
            **{k:rec[k] for k in ("dbf_cache_hit","decode_and_integrity_s","canonical_write_s",
                                    "raw_reconciliation_s","dbf_crc32","parquet_bytes","parquet_sha256")}})
    save_csv(dest / "partitions.csv",stats)
    source = db.execute("""SELECT count(*), count(DISTINCT AP_CNSPCN) FILTER(WHERE active AND token_status='usable'),
        count(*)-count(DISTINCT raw_record) FROM observations""").fetchall()[0]
    (dest / "comparison.json").write_text(json.dumps({
        "runs":{run.name:entry for run,entry in zip(runs,metadata)}, "releases_per_run":14,
        "repeated_full_record_token_and_delta_multisets_equal":True,
        "repeated_facility_csv_and_report_equal":True,"B_token_and_record_multisets_contained_in_A":True,
        "prior_release_counts_and_delta_balance_verified":True,"source_rows":source[0],
        "usable_tokens_in_12_files":source[1],"excess_byte_identical_native_rows_across_all_files":source[2]},
        indent=2)+"\n",encoding="utf8")
    print(f"Verified all 14 deliveries across both runs. Results in {dest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first")
    parser.add_argument("second")
    args = parser.parse_args()
    destination = Path("experiments/v1") / (args.first+"_"+args.second)
    destination.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as db:
        db.execute("SET threads=2")
        measure(db, RUNS / args.first, RUNS / args.second, destination)
