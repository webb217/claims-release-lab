"""Working-data transitions and local publication behavior using actual 2023 ES rows."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

import duckdb
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from v1_inspect import open_evidence
from v1_prepare import inventory
from v2_pilot import seed
from v2_release import publish, read, run_release


@pytest.fixture(scope="module")
def june(tmp_path_factory):
    root=tmp_path_factory.mktemp("actual-june")
    folder,times=run_release(root,"A","2023-06",inventory())
    assert times["method"]=="initial"
    return folder


def test_repeat_request_preserves_completed_release(tmp_path,june):
    seed(tmp_path,june)
    pointer=tmp_path/"current.json"
    original=pointer.read_bytes()
    result,times=run_release(tmp_path,"A","2023-06",inventory())
    assert result==june and times["method"]=="idempotent"
    assert pointer.read_bytes()==original


def test_failed_publication_retry_and_source_backed_propagation(tmp_path,june):
    seed(tmp_path,june)
    pointer=tmp_path/"current.json"
    previous=read(pointer)
    def fail_after_write(folder):
        assert (folder/"release.json").is_file()
        raise RuntimeError("injected before pointer replacement")
    with pytest.raises(RuntimeError,match="injected"):
        run_release(tmp_path,"A","2023-07",inventory(),before_publish=fail_after_write)
    assert read(pointer)==previous
    july,_=run_release(tmp_path,"A","2023-07",inventory())
    assert (tmp_path/read(pointer)["directory"]).resolve()==july
    with pytest.raises(RuntimeError,match="changed during build"):
        publish(tmp_path,previous,june)
    check_transitions(july)
    assert read(july/"release.json")["verification"]["full_record_and_token_multisets_equal"]


def check_transitions(july):
    # Work from every source token with a basket observation, independently of either engine.
    with duckdb.connect() as db:
        open_evidence(db,inventory()[:7])
        codes=read(Path("configs/A.json"))["procedure_codes"]
        records=db.execute("""WITH usable AS (SELECT * FROM observations
              WHERE active AND token_status='usable')
            SELECT AP_CNSPCN,locator,period,AP_CMP,AP_PRIPAL,AP_CODUNI FROM usable
            WHERE AP_CNSPCN IN (SELECT AP_CNSPCN FROM usable WHERE AP_PRIPAL IN (SELECT unnest(?)))""",
            [codes]).fetchall()
    source=defaultdict(list)
    for token,*row in records:
        source[token.hex()].append(row)
    cases=list(map(json.loads,(july/"cases.jsonl").read_text().splitlines()))
    lookup={c["token_hex"]:c for c in cases}
    assert len(lookup)==len(cases)
    ledger=defaultdict(list)
    for row in map(json.loads,(july/"ledger.jsonl").read_text().splitlines()):
        ledger[row["case_id"]].append(row)
    groups=Counter()
    for token,rows in source.items():
        before=[r for r in rows if r[1]<="2023-06" and "202301"<=r[2]<="202306"]
        after=[r for r in rows if "202302"<=r[2]<="202307"]
        def qualifies(history):
            return len({r[2] for r in history if r[3] in codes})>=2
        was,now=qualifies(before),qualifies(after)
        if was==now:
            continue
        state="entered" if now else "exited"
        groups[state]+=1
        case=lookup.get(token)
        assert case is not None and case["membership"]==state
        old={r[0] for r in before}
        new={r[0] for r in after}
        if (case["before_history"]!=(sorted(old) if was else []) or
                case["after_history"]!=(sorted(new) if now else [])):
            pytest.fail("Transition history differs from actual source occurrences")
        if was and not qualifies([r for r in after if r[1]<="2023-06"]) and qualifies(
                [r for r in rows if "202301"<=r[2]<="202306"]):
            groups["clock expiry"]+=1
            assert case["minimal_sufficient_changes_to_membership"]==[["clock"]]
        changes=ledger[case["case_id"]]
        if Counter(r["row"] for r in changes)!=Counter(new if now else old):
            pytest.fail("Transition ledger differs from source")
        assert all(r["direction"]==("added" if now else "removed") for r in changes)
        if now:
            if old & new:
                groups["historical expansion"]+=1
            for r in changes:
                assert ("historical_scope_expansion" in r["labels"])==(r["row"] in old)
        impact=Counter((r[4],r[2]) for r in (after if now else before))
        sign=1 if now else -1
        if case["facility_month_effects"]!=[[*k,sign*v,sign] for k,v in sorted(impact.items())]:
            pytest.fail("Facility/month impact differs from source")
    for reason in ("entered","exited","clock expiry","historical expansion"):
        if not groups[reason]:
            pytest.fail("Coverage absent for "+reason)
        print(reason,groups[reason])


def test_contract_and_removed_partition_fall_back(tmp_path,june):
    seed(tmp_path,june)
    switched,_=run_release(tmp_path,"B","2023-06",inventory())
    s=read(switched/"release.json")
    assert s["method"]=="fallback" and s["reason"]=="declared configuration change"
    assert s["attribution"]["overlapping_label_counts"]["declared_configuration_change"]==s["counts"]["removed"]>0
    items=inventory()
    items[1]=dict(items[1],local_path=str(tmp_path/"withheld_actual_february.dbc"))
    partial,_=run_release(tmp_path,"B","2023-06",items)
    p=read(partial/"release.json")
    assert p["method"]=="fallback" and p["missing_files"]==["AMES2302.dbc"]
    assert p["verification"]["full_record_and_token_multisets_equal"]
    resumed,_=run_release(tmp_path,"B","2023-06",inventory())
    assert read(resumed/"release.json")["method"]=="incremental"
    assert read(resumed/"release.json")["counts"]["delivered_rows"]==s["counts"]["delivered_rows"]
