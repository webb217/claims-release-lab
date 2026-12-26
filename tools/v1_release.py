"""Full rebuild for either approved contract over pinned ES SIA-AM files."""
import argparse
from datetime import datetime, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import platform
import re
from time import perf_counter
from uuid import uuid4

import duckdb

from v1_prepare import CACHE, MANIFEST, digest, inventory, prepare
from v1_verify import verify

RUNS = Path("private/v1/runs")
CONTRACTS = ("A", "B")


def validate_config(cfg):
    codes = cfg.get("procedure_codes")
    if (set(cfg) != {"source", "state", "procedure_codes", "qualification_window_months",
                     "minimum_distinct_production_months", "history_window_months", "history_scope"}
            or (cfg["source"], cfg["state"], cfg["history_scope"]) != ("SIA-AM", "ES", "all_observed_procedures")
            or any(type(cfg[k]) is not int or cfg[k] != 6 for k in ("history_window_months","qualification_window_months"))
            or type(cfg["minimum_distinct_production_months"]) is not int
            or cfg["minimum_distinct_production_months"] not in (2, 3)
            or not isinstance(codes, list) or not codes
            or any(not isinstance(c, str) or not re.fullmatch(r"[0-9]{10}", c) for c in codes)
            or len(codes) != len(set(codes))):
        raise ValueError("Invalid ES SIA-AM contract. Check domain, codes, six-month windows and threshold.")


def snapshot(items, month):
    expected = [p for p in items if p["period"] <= month]
    loaded, missing, paths = [], [], []
    for p in expected:
        if not Path(p["local_path"]).is_file():
            missing.append(p["file"])
            continue
        rec = prepare(p)
        if (rec["file"], rec["file_sha256"]) != (p["file"], p["sha256"]):
            raise ValueError("Canonical receipt differs from source manifest")
        loaded.append(p)
        paths.append(str(CACHE / p["sha256"] / "rows.parquet"))
    if not loaded:
        raise ValueError("No source coverage for this snapshot")
    return loaded, missing, paths


def retrieve(db, start, end, config):
    """Qualify distinct (native token, production month) pairs, then expand history."""
    db.execute("""CREATE OR REPLACE TEMP TABLE qualifying_tokens AS
        SELECT AP_CNSPCN FROM (
            SELECT DISTINCT AP_CNSPCN, AP_CMP FROM source_rows
            WHERE active AND token_status='usable' AND AP_CMP >= ? AND AP_CMP < ?
              AND AP_PRIPAL IN (SELECT unnest(?))
        ) months GROUP BY AP_CNSPCN HAVING count(*) >= ?""",
               [start, end, config["procedure_codes"], config["minimum_distinct_production_months"]])
    split = perf_counter()
    db.execute("""CREATE OR REPLACE TEMP TABLE delivery AS
        SELECT s.* FROM source_rows s SEMI JOIN qualifying_tokens q USING (AP_CNSPCN)
        WHERE s.active AND s.AP_CMP >= ? AND s.AP_CMP < ?""", [start, end])
    return split


def save_changes(db, path):
    # Pair identical native row contents by occurrence rank only to choose physical witnesses.
    db.execute("""COPY (
        WITH old AS (
            SELECT raw_record,file_sha256,source_row,row_number() OVER
               (PARTITION BY raw_record ORDER BY file_sha256,source_row) AS occurrence FROM prior_rows
        ), new AS (
            SELECT raw_record,file_sha256,source_row,row_number() OVER
               (PARTITION BY raw_record ORDER BY file_sha256,source_row) AS occurrence FROM saved_rows
        )
        SELECT 'added' AS direction,new.* FROM new ANTI JOIN old USING(raw_record,occurrence)
        UNION ALL SELECT 'removed' AS direction,old.* FROM old ANTI JOIN new USING(raw_record,occurrence)
        ORDER BY direction,file_sha256,source_row
    ) TO ? (FORMAT parquet, COMPRESSION zstd)""", [str(path)])


def report(summary):
    files = "".join(f"<li>{p['file']} <code>{p['sha256']}</code></li>" for p in summary["loaded"])
    c = summary["counts"]
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>ES medication authorization release</title>
<style>body{{max-width:58rem;margin:3rem auto;padding:0 1rem;font:16px/1.5 system-ui;color:#203849}}
h1,h2{{line-height:1.2}}code{{font-size:.85rem;overflow-wrap:anywhere}}li{{margin:.3rem 0}}</style>
<h1>ES medication authorization release</h1><p>{summary['month']} &nbsp; Contract {summary['contract']}</p>
<p><b>{c['delivered_rows']:,} source rows</b> for <b>{c['qualified_tokens']:,} distinct source tokens</b>.</p>
<p>Production window [{summary['start']}, {summary['end']}). Qualify on either of
{', '.join(summary['config']['procedure_codes'])} in at least {summary['config']['minimum_distinct_production_months']}
distinct months. Retrieve all active in-window AM observations for selected tokens.</p>
<p>{c['added']:,} occurrences added and {c['removed']:,} removed. Comparison basis:
{html.escape(summary['comparison'])}.</p><h2>Coverage and provenance</h2>
<p>{summary['coverage']}. Missing expected files: {', '.join(summary['missing_files']) or 'none'}.
Processing files define availability in this local replay. Extracts count administrative observations.</p>
<ul>{files}</ul><p>Configuration SHA-256 <code>{summary['config_sha256']}</code></p>
<p>See the accompanying facility_month.csv for counts by establishment and production month.</p></html>"""


def month_key(year, month):
    year_offset, month_zero = divmod(month-1,12)
    return f"{year+year_offset:04}{month_zero+1:02}"


def release(db, run, name, month, config, cfg_hash, previous, items):
    begin = perf_counter()
    tag = month.replace("-", "") + "-" + name
    folder = run / tag
    folder.mkdir()
    loaded, missing, paths = snapshot(items, month)
    db.read_parquet(paths).create_view("source_rows", replace=True)
    y,m = map(int,month.split("-"))
    start,end = month_key(y, m-5),month_key(y,m+1)
    t0 = perf_counter()
    split = retrieve(db,start,end,config)
    t1 = perf_counter()
    db.execute("COPY (SELECT * FROM delivery ORDER BY file_sha256, source_row) TO ? (FORMAT parquet, COMPRESSION zstd)",
               [str(folder / "records.parquet")])
    db.execute("COPY (SELECT * FROM qualifying_tokens ORDER BY AP_CNSPCN) TO ? (FORMAT parquet)",
               [str(folder / "tokens.parquet")])
    db.read_parquet(str(folder / "records.parquet")).create_view("saved_rows", replace=True)
    db.read_parquet(str(folder / "tokens.parquet")).create_view("saved_tokens", replace=True)
    t2 = perf_counter()
    if previous:
        db.read_parquet(str(previous / "records.parquet")).create_view("prior_rows", replace=True)
    else:
        db.sql("SELECT * FROM saved_rows WHERE false").create_view("prior_rows", replace=True)
    db.execute("""COPY (SELECT AP_CODUNI,AP_CMP,count(*) source_rows,count(DISTINCT AP_CNSPCN) distinct_tokens
               FROM saved_rows GROUP BY ALL ORDER BY AP_CODUNI,AP_CMP) TO ? (HEADER, FORMAT csv)""",
               [str(folder / "facility_month.csv")])
    save_changes(db,folder / "changes.parquet")
    change_counts = dict(db.execute("SELECT direction,count(*) FROM read_parquet(?) GROUP BY direction",
                                    [str(folder / "changes.parquet")]).fetchall())
    rows,tokens = db.execute("SELECT count(*),count(DISTINCT AP_CNSPCN) FROM saved_rows").fetchone()
    c = {"qualified_tokens": tokens, "delivered_rows": rows, "added": change_counts.get("added",0),
         "removed": change_counts.get("removed",0)}
    prior_name = previous.name if previous else None
    s = {"month": month, "contract": name, "config": config, "config_sha256": cfg_hash,
         "start": start, "end": end, "comparison": prior_name or "initial delivery against empty output",
         "coverage": "partial" if missing else "complete for expected processing files",
         "missing_files": missing, "loaded": [{k:p[k] for k in ("period","file","sha256","acquired_utc")} for p in loaded],
         "counts": c}
    (folder/"report.html").write_text(report(s),encoding="utf8")
    t3 = perf_counter()
    s["verification"] = verify(db,folder,month,config,prior_name)
    t4 = perf_counter()
    workload = db.execute("""SELECT count(*),count_if(active AND token_status='usable' AND AP_CMP>=? AND AP_CMP<?),
                 count(DISTINCT AP_CNSPCN) FILTER (WHERE active AND token_status='usable' AND AP_CMP>=? AND AP_CMP<?),
                 count_if(token_status!='usable'),count_if(NOT active) FROM source_rows""",
                          [start,end,start,end]).fetchall()[0]
    s["workload"] = dict(zip(("loaded_rows","in_window_usable_rows","in_window_usable_tokens",
                              "excluded_token_rows","inactive_rows"), workload))
    s["output_bytes"] = {p.name:p.stat().st_size for p in folder.iterdir() if p.is_file()}
    s["timings_s"] = {"input_integrity_and_open":t0-begin,"qualify":split-t0,"expand":t1-split,
                      "retrieval":t1-t0,"write_extract":t2-t1,"delta_summary_report":t3-t2,
                      "verify":t4-t3,"measure_workload":perf_counter()-t4}
    s["timings_s"]["elapsed"] = perf_counter()-begin
    (folder/"release.json").write_text(json.dumps(s,indent=2)+"\n", encoding="utf8")
    return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="Last analytical month, 2023-06 to 2023-12")
    parser.add_argument("--from-month", help="First month of a consecutive series (default: --month)")
    parser.add_argument("--config", choices=CONTRACTS, action="append", help="Default: both A and B")
    args = parser.parse_args()
    first = args.from_month or args.month
    months = [f"2023-{m:02}" for m in range(6,13)]
    if first not in months or args.month not in months or first > args.month:
        parser.error("Select a June–December 2023 working month or consecutive range.")
    names = list(dict.fromkeys(args.config or CONTRACTS))
    configs = {}
    for name in names:
        data = Path(f"configs/{name}.json").read_bytes()
        cfg = json.loads(data)
        validate_config(cfg)
        configs[name] = cfg, hashlib.sha256(data).hexdigest()
    items = inventory()
    run = RUNS / uuid4().hex[:12]
    run.mkdir(parents=True)
    print("Run:",run,flush=True)
    with duckdb.connect() as db:
        db.execute("SET threads=2")
        db.execute("SET enable_progress_bar=false")
        prior = {}
        for month in months[months.index(first):months.index(args.month)+1]:
            for name in names:
                prior[name] = release(db,run,name,month,*configs[name],prior.get(name),items)
                print(prior[name].name, "verified", flush=True)
    identity = {"completed_utc":datetime.now(timezone.utc).isoformat(),"duckdb":duckdb.__version__,
                "python":platform.python_version(),"platform":platform.platform(),"processor":platform.processor(),
                "logical_cpus":os.cpu_count(),"duckdb_threads":2,"manifest_sha256":digest(MANIFEST),
                "code_sha256":{str(p):digest(p) for p in map(Path,["tools/v1_release.py","tools/v1_verify.py",
                    "tools/v1_prepare.py","tools/j1_qualify.py","sql/v1_reference.sql"])}}
    (run/"complete.json").write_text(json.dumps(identity,indent=2)+"\n", encoding="utf8")


if __name__ == "__main__":
    main()
