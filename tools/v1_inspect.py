"""Build the ordered working-data case index or expand one case at a saved release."""
import argparse
import json
from pathlib import Path

import duckdb

from j1_qualify import case_prefix
from v1_prepare import CACHE, inventory
from v1_release import RUNS


def read(path):
    return path.read_text(encoding="utf8")


def write(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf8")


def open_evidence(db, items):
    paths = [str(CACHE / p["sha256"] / "rows.parquet") for p in items]
    db.read_parquet(paths).create_view("physical")
    db.execute("CREATE TEMP TABLE files (file_sha256 VARCHAR, period VARCHAR, prefix VARCHAR)")
    db.executemany("INSERT INTO files VALUES (?,?,?)",
                   [(p["sha256"], p["period"], case_prefix(p)) for p in items])
    db.execute("""CREATE TEMP VIEW observations AS SELECT physical.*,files.period,
               prefix || '-' || lpad(source_row::VARCHAR,6,'0') AS locator
               FROM physical JOIN files USING(file_sha256)""")


def make_index(db, dest):
    # A locator sorts by filename and then by the fixed-width, one-based row position.
    db.execute("""COPY (SELECT min(locator) AS case_id, count(*) AS active_usable_rows
               FROM observations WHERE active AND token_status='usable'
               GROUP BY AP_CNSPCN ORDER BY case_id) TO ? (FORMAT CSV, HEADER)""",
               [str(dest / "eligible_index.csv")])


def expand(db, run, dest, case, month):
    token_row = db.execute("SELECT AP_CNSPCN,token_status FROM observations WHERE locator=?", [case]).fetchall()
    if len(token_row) != 1:
        raise ValueError("Unknown physical case locator in the working inventory")
    token, status = token_row[0]
    folder = dest / case / month
    folder.mkdir(parents=True, exist_ok=True)
    releases = {c: run / (month.replace("-", "") + "-" + c) for c in ("A", "B")}
    specs = {c: json.loads(read(path / "release.json")) for c, path in releases.items()}
    spec = specs["A"]
    basket = spec["config"]["procedure_codes"]
    for field in ("start", "end", "loaded", "missing_files"):
        assert specs["B"][field] == spec[field]
    assert specs["B"]["config"]["procedure_codes"] == basket
    hashes = [p["sha256"] for p in spec["loaded"]]
    result = db.execute("""SELECT * FROM observations WHERE AP_CNSPCN=?
                        AND file_sha256 IN (SELECT unnest(?)) AND (? OR locator=?)
                        ORDER BY locator""", [token, hashes, status == "usable", case])
    columns = [col[0] for col in result.description]
    rows = [dict(zip(columns, values)) for values in result.fetchall()]
    history = [r for r in rows if r["active"] and r["token_status"] == "usable"
               and spec["start"] <= r["AP_CMP"] < spec["end"]]
    months = sorted({r["AP_CMP"] for r in history if r["AP_PRIPAL"] in basket})
    # Keep fixed-width text intact. Encode binary fields explicitly and reversibly as hex.
    for row in rows:
        for name in ("AP_CNSPCN", "raw_record"):
            row[name + "_hex"] = row.pop(name).hex()
    evidence = {"case_id": case, "analytical_month": month, "run": run.name,
                "start_inclusive": spec["start"], "end_exclusive": spec["end"],
                "loaded_files": spec["loaded"], "missing_files": spec["missing_files"],
                "contracts": {k: v["config"] for k, v in specs.items()},
                "complete_observations_for_token_in_loaded_files": rows}
    write(folder / "evidence.json", evidence)
    answers = {}
    for name, release in releases.items():
        expected = len(months) >= specs[name]["config"]["minimum_distinct_production_months"]
        expected_ids = [r["locator"] for r in history] if expected else []
        selected = db.execute("SELECT count(*) FROM read_parquet(?) WHERE AP_CNSPCN=?",
                              [str(release / "tokens.parquet"), token]).fetchall()[0][0]
        actual = db.execute("""SELECT prefix || '-' || lpad(source_row::VARCHAR,6,'0') AS id
                            FROM read_parquet(?) JOIN files USING (file_sha256)
                            WHERE AP_CNSPCN=? ORDER BY id""",
                            [str(release / "records.parquet"), token]).fetchall()
        actual_ids = [v[0] for v in actual]
        assert selected == int(expected) and actual_ids == expected_ids
        answers[name] = {"expected_selection": expected, "delivered_selection": bool(selected),
                         "expected_rows": expected_ids, "delivered_rows": actual_ids}
    write(folder / "answer.json", {"distinct_matching_months": months, "results": answers})
    return [case, month, len(rows), ",".join(months), len(answers["A"]["delivered_rows"]),
            len(answers["B"]["delivered_rows"])]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, help="ID of a complete June-December A/B run")
    parser.add_argument("--case", help="Physical anchor from the eligible index")
    parser.add_argument("--month", choices=[f"2023-{m:02}" for m in range(6,13)], default="2023-12")
    args = parser.parse_args()
    run = RUNS / args.run
    if not (run / "complete.json").is_file():
        parser.error("Choose a completed V1 run")
    dest = Path("private/v1/inspection") / run.name
    dest.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as db:
        open_evidence(db, inventory())
        if args.case:
            expand(db, run, dest, args.case, args.month)
            print(dest / args.case / args.month / "evidence.json")
            return
        make_index(db, dest)
        print(dest / "eligible_index.csv")


if __name__ == "__main__":
    main()
