"""V1 regression checks on unchanged ES authorization observations, Juneâ€“December 2023."""
import json
from pathlib import Path
import sys

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from v1_inspect import open_evidence
from v1_prepare import inventory
from v1_release import month_key, release, retrieve, snapshot, validate_config


def cfg(name):
    return json.loads(Path(f"configs/{name}.json").read_text())


@pytest.fixture
def db():
    with duckdb.connect() as connection:
        connection.execute("SET threads=2")
        open_evidence(connection, inventory())
        yield connection


def coverage(db, label, query):
    count = db.execute("SELECT count(*) FROM (" + query + ")").fetchone()[0]
    if not count:
        pytest.fail("Coverage absent for " + label)
    print(label, count)


def grade(db, name, clock, subset="true"):
    """Independent month enumeration, then compare every projected occurrence and token."""
    db.execute(f"""CREATE OR REPLACE TEMP VIEW source_rows AS SELECT * FROM observations
                   WHERE period <= '2023-{clock:02}' AND ({subset})""")
    db.execute(f"""CREATE OR REPLACE TEMP TABLE reference_request AS
                   SELECT DATE '2023-{clock:02}-01' analytical_month, ? minimum_months""",
               [2 if name == "A" else 3])
    db.execute("CREATE OR REPLACE TEMP TABLE reference_basket AS SELECT unnest(?) code",
               [cfg(name)["procedure_codes"]])
    db.execute(Path("sql/v1_reference.sql").read_text(encoding="utf8"))
    retrieve(db, month_key(2023, clock-5), month_key(2023, clock+1), cfg(name))
    fields = "file_sha256, source_row, raw_record, AP_CNSPCN, AP_CODUNI, AP_CMP"
    for left, right, cols in (("delivery", "reference_records", fields),
                              ("qualifying_tokens", "reference_tokens", "AP_CNSPCN")):
        for x, y in ((left, right), (right, left)):
            assert not db.execute(f"""SELECT EXISTS(SELECT {cols} FROM {x}
                                   EXCEPT ALL SELECT {cols} FROM {y})""").fetchone()[0]


@pytest.mark.parametrize(("name", "clock"), [("A", 6), ("B", 6), ("A", 7), ("B", 7)])
def test_threshold_crossing_includes_earlier_other_procedures(db, name, clock):
    # Find the entire group in source data before looking at any production answers.
    db.execute("""CREATE TEMP TABLE crossing AS
        WITH raw AS (SELECT *, AP_PRIPAL IN (SELECT unnest(?)) hit
            FROM observations WHERE active AND token_status='usable' AND period <= '2023-07')
        SELECT AP_CNSPCN FROM raw GROUP BY AP_CNSPCN
        HAVING count(DISTINCT AP_CMP) FILTER (hit AND period<='2023-06'
              AND AP_CMP BETWEEN '202301' AND '202306')=2
           AND count(DISTINCT AP_CMP) FILTER (hit AND AP_CMP BETWEEN '202302' AND '202307')=3
           AND min(AP_CMP) FILTER (NOT hit AND period<='2023-06' AND AP_CMP>='202302')
               < min(AP_CMP) FILTER (hit)""", [cfg("A")["procedure_codes"]])
    coverage(db, "Two to three months with earlier non-basket history", "SELECT * FROM crossing")
    grade(db, name, clock, "AP_CNSPCN IN (SELECT * FROM crossing)")
    expected = db.execute("SELECT count(*) FROM crossing").fetchone()[0] if name=="A" or clock==7 else 0
    assert db.execute("SELECT count(*) FROM qualifying_tokens").fetchone()[0] == expected


def repeated(db):
    db.execute("""CREATE TEMP TABLE repeated AS SELECT AP_CNSPCN,AP_CMP FROM observations
        WHERE active AND token_status='usable' AND AP_CMP BETWEEN '202307' AND '202312'
          AND AP_PRIPAL IN (SELECT unnest(?)) GROUP BY ALL HAVING count(*)>=2""",
        [cfg("A")["procedure_codes"]])
    coverage(db, "Multiple matches in a single month", "SELECT * FROM repeated")


def test_multiple_actual_basket_occurrences_count_as_one_month(db):
    repeated(db)
    # Each controlled subset retains the unmodified observations from one production month.
    for month, in db.execute("SELECT DISTINCT AP_CMP FROM repeated").fetchall():
        grade(db, "A", 12, f"""AP_CMP='{month}' AND AP_CNSPCN IN
              (SELECT AP_CNSPCN FROM repeated WHERE AP_CMP='{month}')""")
        assert db.execute("SELECT count(*) FROM delivery").fetchone()[0] == 0


def test_same_month_physical_occurrences_both_delivered(db):
    repeated(db)
    grade(db, "B", 12, "AP_CNSPCN IN (SELECT AP_CNSPCN FROM repeated)")
    coverage(db, "Repeated matches in B history", """SELECT AP_CNSPCN,AP_CMP FROM reference_records
        JOIN source_rows USING (AP_CNSPCN,file_sha256,source_row,AP_CMP)
        WHERE AP_PRIPAL IN (SELECT code FROM reference_basket)
        GROUP BY ALL HAVING count(*)>=2""")


def test_late_records_first_available_in_processing_partition(db):
    grade(db, "A", 6)
    witnessed = False
    for month in range(7, 13):
        db.execute("""CREATE OR REPLACE TEMP TABLE prior_delivery AS
                      SELECT file_sha256,source_row FROM delivery""")
        grade(db, "A", month)
        db.execute("""CREATE OR REPLACE TEMP TABLE late AS SELECT file_sha256,source_row FROM source_rows
            JOIN reference_records USING(file_sha256,source_row,AP_CMP)
            WHERE AP_CMP < AP_MVM AND AP_MVM=? AND period=?""",
            [f"2023{month:02}", f"2023-{month:02}"])
        if db.execute("SELECT count(*) FROM late").fetchone()[0]:
            witnessed = True
        assert db.execute("""SELECT count(*) FROM prior_delivery JOIN late
                           USING(file_sha256,source_row)""").fetchone()[0] == 0
    if not witnessed:
        pytest.fail("Coverage absent for late production entering a later delivery")


def test_late_processing_and_expiry_use_production_month(db):
    db.execute("""CREATE TEMP TABLE late AS SELECT DISTINCT AP_CNSPCN, AP_CMP FROM observations
        WHERE active AND token_status='usable' AND AP_CMP<AP_MVM AND period <= '2023-06'""")
    coverage(db, "Prior-year production processed this year", "SELECT * FROM late WHERE AP_CMP<'202301'")
    coverage(db, "Expiring production processed later", "SELECT * FROM late WHERE AP_CMP='202301'")
    for clock in (6, 7):
        grade(db, "A", clock, "AP_CNSPCN IN (SELECT AP_CNSPCN FROM late)")
        assert db.execute("SELECT count(*) FROM delivery WHERE AP_CMP<?",
                          [f"2023{clock-5:02}"]).fetchone()[0] == 0


def test_partial_source_is_accounted_and_reference_checked(db, tmp_path):
    items = inventory()[:6]
    # Withhold one genuine partition from the June snapshot without changing any source row.
    items[1] = dict(items[1], local_path=str(tmp_path / "absent.dbc"))
    folder = release(db, tmp_path, "A", "2023-06", cfg("A"), "test-only", None, items)
    receipt = json.loads((folder / "release.json").read_text())
    assert receipt["coverage"] == "partial" and receipt["missing_files"] == ["AMES2302.dbc"]
    assert receipt["workload"]["loaded_rows"] == 410170-66259
    assert receipt["verification"]["full_record_and_token_multisets_equal"]
    with pytest.raises(ValueError, match="No source coverage"):
        snapshot([items[1]], "2023-06")


def test_raw_screen_and_physical_multiplicity(db):
    # The byte-reconciled census establishes whether a genuine excluded/identical case exists.
    rows = db.execute("""SELECT count(*),count(DISTINCT locator),count_if(NOT active),
        count_if(token_status!='usable'),count(*)-count(DISTINCT raw_record) FROM observations""").fetchall()
    assert rows == [(846308,846308,0,0,0)]


@pytest.mark.parametrize("change", [
    {"minimum_distinct_production_months": True}, {"history_window_months": 5},
    {"procedure_codes": ["604500092"]}, {"procedure_codes": []}, {"state": "RJ"},
])
def test_invalid_software_configuration(change):
    with pytest.raises(ValueError):
        validate_config(cfg("A") | change)


def test_approved_configuration_difference():
    a, b = cfg("A"), cfg("B")
    assert a["procedure_codes"] == ["0604500092", "0604500106"]
    assert a["minimum_distinct_production_months"] == 2
    assert a | {"minimum_distinct_production_months": 3} == b
