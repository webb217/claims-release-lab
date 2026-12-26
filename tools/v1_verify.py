"""Grade saved delivery artifacts against the independent SQL and native source rows."""
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path


def compare(db, expected, actual, name, folder):
    for side, left, right in [("missing", expected, actual), ("unexpected", actual, expected)]:
        sql = f"SELECT * FROM ({left}) EXCEPT ALL SELECT * FROM ({right})"
        if db.execute(f"SELECT EXISTS(SELECT 1 FROM ({sql}))").fetchone()[0]:
            db.execute(f"COPY ({sql}) TO ? (FORMAT parquet)", [str(folder / f"{name}_{side}.parquet")])
            raise AssertionError(f"{name}: {side} occurrences. Private evidence: {folder}")


def verify(db, folder, month, config, previous):
    db.execute("CREATE OR REPLACE TEMP TABLE reference_request AS SELECT ?::DATE analytical_month, "
               "?::INTEGER minimum_months", [date.fromisoformat(month+"-01"), config["minimum_distinct_production_months"]])
    db.execute("CREATE OR REPLACE TEMP TABLE reference_basket AS SELECT unnest(?) code", [config["procedure_codes"]])
    db.execute(Path("sql/v1_reference.sql").read_text(encoding="utf8"))
    compare(db, "SELECT AP_CNSPCN FROM reference_tokens", "SELECT * FROM saved_tokens", "tokens", folder)
    expected_rows = """SELECT s.* FROM source_rows s JOIN reference_records r USING(file_sha256, source_row)"""
    compare(db, expected_rows, "SELECT * FROM saved_rows", "full_records", folder)
    compare(db, "SELECT file_sha256, source_row, raw_record, AP_CNSPCN, AP_CODUNI, AP_CMP FROM reference_records",
            "SELECT file_sha256, source_row, raw_record, AP_CNSPCN, AP_CODUNI, AP_CMP FROM saved_rows",
            "record_provenance", folder)
    projection = "SELECT raw_record, AP_CNSPCN, AP_CODUNI, AP_CMP, file_sha256, source_row FROM "
    current = db.execute(projection+"saved_rows").fetchall()
    prior = db.execute(projection+"prior_rows").fetchall()
    facility_rows, facility_tokens = Counter(), defaultdict(set)
    for _, token, facility, production, _, _ in current:
        key = facility, production
        facility_rows[key] += 1
        facility_tokens[key].add(token)
    import csv
    with (folder / "facility_month.csv").open(newline="", encoding="utf8") as f:
        saved = [(r["AP_CODUNI"], r["AP_CMP"], int(r["source_rows"]), int(r["distinct_tokens"]))
                 for r in csv.DictReader(f)]
    assert sorted(saved) == sorted((*k, n, len(facility_tokens[k])) for k, n in facility_rows.items())
    before = Counter(row[0] for row in prior)
    after = Counter(row[0] for row in current)
    changes = db.execute("SELECT direction,raw_record,file_sha256,source_row FROM read_parquet(?)",
                         [str(folder / "changes.parquet")]).fetchall()
    for direction, expected, source in [("added", after-before, current), ("removed", before-after, prior)]:
        witnesses = [(raw, sha, pos) for tag, raw, sha, pos in changes if tag == direction]
        assert Counter(raw for raw, _, _ in witnesses) == expected
        assert not (Counter(witnesses) - Counter((r[0], r[4], r[5]) for r in source))
    assert len(changes) == (after-before).total() + (before-after).total()
    old_history, new_history = defaultdict(Counter), defaultdict(Counter)
    for raw, token, *_ in prior:
        old_history[token][raw] += 1
    for raw, token, *_ in current:
        new_history[token][raw] += 1
    return {"full_record_and_token_multisets_equal": True, "facility_summary_equal": True,
            "change_multisets_and_witnesses_equal": True, "previous_release": previous,
            "prior_delivered_rows": len(prior), "unchanged_prior_occurrences": (after & before).total(),
            "prior_delivered_tokens": len(old_history),
            "prior_tokens_with_identical_delivered_history": sum(
                new_history.get(t) == history for t, history in old_history.items())}
