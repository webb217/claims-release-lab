"""Publish one monthly ES AM delivery, preserving an immutable verified predecessor."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import duckdb

from v1_prepare import CACHE, digest, inventory
from v1_release import month_key, report, retrieve, save_changes, snapshot, validate_config
from v1_verify import compare, verify
from v2_explain import explain


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf8")


def copy_table(db, query, path):
    db.execute(f"COPY ({query}) TO ? (FORMAT parquet, COMPRESSION zstd)", [str(path)])


def view(db, name, files):
    db.read_parquet(files).create_view(name, replace=True)


@contextmanager
def publication_lock(root):
    # Native advisory lock is released by the OS if the process fails.
    with (root / "publish.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def publish(root, predecessor, folder):
    pointer = root / "current.json"
    with publication_lock(root):
        if (read(pointer) if pointer.exists() else None) != predecessor:
            raise RuntimeError("Current release changed during build. Retry from its new state.")
        temp = root / (folder.name + ".tmp")
        write(temp, {"directory": os.path.relpath(folder, root), "receipt_sha256": digest(folder/"release.json")})
        os.replace(temp, pointer)


def choose_path(mode, old, new, prior):
    if old is None:
        return "initial", "first delivery"
    if mode == "full":
        return "full", "requested full comparator"
    if old["config"] != new["config"]:
        return "fallback", "declared configuration change"
    if new["month"] < old["month"]:
        return "fallback", "analytical clock moved backwards"
    previous = {(i["period"],i["sha256"]) for i in old["loaded"]}
    current = {(i["period"],i["sha256"]) for i in new["loaded"]}
    if not previous <= current:
        return "fallback", "previous source version missing or replaced"
    state = prior / "matching_months.parquet"
    if old.get("state_version") != 1 or not state.exists() or digest(state) != old["hashes"].get(state.name):
        return "fallback", "previous qualification state unavailable or incompatible"
    return "incremental", "append-only inventory and forward or unchanged clock"


def full_months(db, spec):
    db.execute("""CREATE TEMP TABLE months AS SELECT DISTINCT AP_CNSPCN, AP_CMP FROM source_rows
               WHERE active AND token_status='usable' AND AP_CMP >= ? AND AP_CMP < ?
               AND AP_PRIPAL IN (SELECT unnest(?))""", [spec["start"],spec["end"],spec["config"]["procedure_codes"]])


def incremental(db, prior, old, new):
    # Precisely the physical observations newly visible to the contract at this transition.
    old_hashes = {p["sha256"] for p in old["loaded"]}
    added = [p["sha256"] for p in new["loaded"] if p["sha256"] not in old_hashes]
    db.execute("""CREATE TEMP TABLE delta_keys AS SELECT file_sha256,source_row,AP_CNSPCN,AP_CMP,AP_PRIPAL
        FROM source_rows WHERE active AND token_status='usable' AND AP_CMP>=? AND AP_CMP<?
        AND (file_sha256 IN (SELECT unnest(?::VARCHAR[])) OR AP_CMP<? OR AP_CMP>=?)""",
        [new["start"],new["end"],added,old["start"],old["end"]])
    view(db, "prior_months", str(prior / "matching_months.parquet"))
    db.execute("""CREATE TEMP TABLE months AS SELECT AP_CNSPCN,AP_CMP FROM prior_months WHERE AP_CMP>=? AND AP_CMP<?
        UNION SELECT AP_CNSPCN,AP_CMP FROM delta_keys WHERE AP_PRIPAL IN (SELECT unnest(?))""",
        [new["start"],new["end"],new["config"]["procedure_codes"]])
    db.execute("""CREATE TEMP TABLE qualifying_tokens AS SELECT AP_CNSPCN FROM months GROUP BY AP_CNSPCN
        HAVING count(*)>=?""", [new["config"]["minimum_distinct_production_months"]])
    db.execute("""CREATE TEMP TABLE entrants AS SELECT * FROM qualifying_tokens EXCEPT SELECT * FROM prior_tokens""")
    db.execute("""CREATE TEMP TABLE continuing AS SELECT * FROM qualifying_tokens INTERSECT SELECT * FROM prior_tokens""")
    db.execute("""CREATE TEMP TABLE reuse_rows AS SELECT p.* FROM prior_rows p SEMI JOIN continuing USING (AP_CNSPCN)
        WHERE p.AP_CMP>=? AND p.AP_CMP<?""",[new["start"],new["end"]])
    db.execute("""CREATE TEMP TABLE delivery AS
        SELECT * FROM reuse_rows UNION ALL
        SELECT s.* FROM source_rows s JOIN delta_keys k USING(file_sha256,source_row)
            SEMI JOIN continuing c ON c.AP_CNSPCN=s.AP_CNSPCN UNION ALL
        SELECT s.* FROM source_rows s SEMI JOIN entrants USING(AP_CNSPCN)
            WHERE s.active AND s.AP_CMP>=? AND s.AP_CMP<?""",[new["start"],new["end"]])


def run_release(root, name, month, items, mode="incremental", loaded_through=None, before_publish=None):
    begin = perf_counter()
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    pointer = root/"current.json"
    predecessor = read(pointer) if pointer.exists() else None
    prior = (root / predecessor["directory"]).resolve() if predecessor else None
    if prior and digest(prior/"release.json") != predecessor["receipt_sha256"]:
        raise ValueError("Prior receipt integrity failure")
    old = read(prior/"release.json") if prior else None
    if prior:
        for product in ("records.parquet","tokens.parquet"):
            if digest(prior/product) != old["hashes"][product]:
                raise ValueError("Prior delivery integrity failure: "+product)
    path = Path("configs")/(name+".json")
    config = read(path)
    validate_config(config)
    loaded, missing, paths = snapshot(items, loaded_through or month)
    year,num = map(int,month.split("-"))
    s = {"month":month,"contract":name,"config":config,"config_sha256":digest(path),
         "start":month_key(year,num-5),"end":month_key(year,num+1),"state_version":1,
         "loaded":[{k:p[k] for k in ("period","file","sha256","acquired_utc")} for p in loaded],
         "missing_files":missing,"coverage":"partial" if missing else "complete for expected processing files",
         "comparison":old["release_id"] if old else "initial delivery against empty output"}
    # Check the identity of reusable state before accepting even an identical request.
    method, reason = choose_path(mode,old,s,prior)
    if method == "incremental" and all(s[k]==old[k] for k in ("month","loaded","missing_files","config_sha256","contract")):
        return prior, {"method":"idempotent","total_s":perf_counter()-begin}
    folder = root/"releases"/uuid4().hex[:12]
    folder.mkdir(parents=True)
    s.update(method=method, reason=reason, release_id=folder.name, prior_directory=str(prior) if prior else None)
    with duckdb.connect() as db:
        db.execute("SET threads=2")
        db.execute("SET enable_progress_bar=false")
        start = perf_counter()
        view(db, "source_rows", paths)
        if prior:
            view(db,"prior_rows",str(prior/"records.parquet"))
            view(db,"prior_tokens",str(prior/"tokens.parquet"))
        else:
            db.sql("SELECT * FROM source_rows WHERE false").create_view("prior_rows")
            db.sql("SELECT AP_CNSPCN FROM prior_rows").create_view("prior_tokens")
        if method == "incremental":
            incremental(db,prior,old,s)
        else:
            retrieve(db,s["start"],s["end"],config)
        copy_table(db,"SELECT * FROM qualifying_tokens ORDER BY AP_CNSPCN",folder/"tokens.parquet")
        copy_table(db,"SELECT * FROM delivery ORDER BY file_sha256,source_row",folder/"records.parquet")
        if method != "full":
            if method != "incremental":
                full_months(db,s)
            copy_table(db,"SELECT * FROM months ORDER BY AP_CNSPCN,AP_CMP",folder/"matching_months.parquet")
        retrieved = perf_counter()
        view(db,"saved_rows",str(folder/"records.parquet"))
        view(db,"saved_tokens",str(folder/"tokens.parquet"))
        save_changes(db, folder/"changes.parquet")
        db.execute("""COPY (SELECT AP_CODUNI,AP_CMP,count(*) source_rows,count(DISTINCT AP_CNSPCN) distinct_tokens
            FROM saved_rows GROUP BY ALL ORDER BY AP_CODUNI,AP_CMP) TO ? (FORMAT csv, HEADER)""",[str(folder/"facility_month.csv")])
        counts = dict(db.execute("SELECT direction,count(*) FROM read_parquet(?) GROUP BY direction",
                                 [str(folder/"changes.parquet")]).fetchall())
        rows,tokens = db.execute("SELECT count(*),count(DISTINCT AP_CNSPCN) FROM saved_rows").fetchall()[0]
        s["counts"] = {"delivered_rows":rows,"qualified_tokens":tokens,"added":counts.get("added",0),"removed":counts.get("removed",0)}
        summary_done = perf_counter()
        s["attribution"] = explain(db,folder,old,s)
        (folder/"report.html").write_text(report(s).replace("</body>","").replace("</html>",
            "<p>Structured change evidence is in cases.jsonl and ledger.jsonl.</p></html>"),encoding="utf8")
        explained = perf_counter()
        s["verification"] = verify(db,folder,month,config,s["comparison"] if old else None)
        if method != "full":
            view(db,"saved_months",str(folder/"matching_months.parquet"))
            compare(db,"SELECT DISTINCT r.AP_CNSPCN,r.AP_CMP FROM source_rows r "
                    "JOIN reference_basket b ON r.AP_PRIPAL=b.code WHERE r.active AND r.token_status='usable' "
                    "AND r.AP_CMP IN (SELECT strftime(analytical_month-i*INTERVAL '1 month','%Y%m') "
                    "FROM reference_request CROSS JOIN range(6) t(i))",
                    "SELECT * FROM saved_months","qualification_state",folder)
        verified = perf_counter()
        n, window_rows = db.execute("""SELECT count(*),count_if(active AND token_status='usable'
            AND AP_CMP>=? AND AP_CMP<?) FROM source_rows""",[s["start"],s["end"]]).fetchall()[0]
        volume = {"loaded_rows":n,"window_rows":window_rows,"qualify_input_rows":window_rows,
                  "reused_delivery_rows":0,"newly_materialized_history_rows":rows}
        if method == "incremental":
            new_rows,reused,old_pairs,entrants = db.execute("""SELECT (SELECT count(*) FROM delta_keys),
               (SELECT count(*) FROM reuse_rows),(SELECT count(*) FROM prior_months),(SELECT count(*) FROM entrants)""").fetchall()[0]
            volume.update(qualify_input_rows=new_rows,reused_delivery_rows=reused,
                          newly_materialized_history_rows=rows-reused,prior_month_pairs_read=old_pairs,
                          entrants_requiring_full_history=entrants)
        s["volume"] = volume
    s["hashes"] = {p.name:digest(p) for p in folder.iterdir() if p.is_file()}
    s["timings"] = {"input_s":start-begin,"retrieval_s":retrieved-start,"summary_ledger_s":summary_done-retrieved,
                    "explanation_s":explained-summary_done,"verify_s":verified-explained}
    write(folder/"release.json",s)
    if before_publish:
        before_publish(folder)
    publish(root,predecessor,folder)
    return folder, {**s["timings"],"method":method,"total_s":perf_counter()-begin}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month",choices=[f"2023-{i:02}" for i in range(6,13)],required=True)
    parser.add_argument("--config",choices=("A","B"),required=True)
    args = parser.parse_args()
    location,times = run_release(Path("private/v2/current")/args.config,args.config,args.month,inventory())
    print(location, times)
