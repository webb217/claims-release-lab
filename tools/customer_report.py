"""Render the February B release comparison from a retained original or replay."""
import argparse
from collections import defaultdict
from html import escape
from pathlib import Path

from v2_inspect import csv_rows, json_lines
from v2_release import read
from v2_test import PRIVATE, PUBLIC


def render(run):
    target = next(r for r in csv_rows(PUBLIC / run / "releases.csv") if r["workload"] == "202402-B")
    root = PRIVATE / run / "B/releases" / target["release_id"]
    current = read(root / "release.json")
    prior = read(Path(current["prior_directory"]) / "release.json")
    counts, prev = current["counts"], prior["counts"]
    attribution = current["attribution"]
    flow = attribution["membership"]
    changes = defaultdict(list)
    for row in json_lines(root / "ledger.jsonl"):
        changes[row["case_id"]].append(row)
    examples = 0
    for case in json_lines(root / "cases.jsonl"):
        controls = case["controls"]
        if case["membership"] != "entered" or len(controls["000"]["months"]) != 2:
            continue
        if controls["010"]["selected"] or controls["100"]["selected"] or len(controls["111"]["months"]) != 3:
            continue
        ledger = changes[case["case_id"]]
        earlier = [r for r in ledger if "historical_scope_expansion" in r["labels"]]
        new = [r for r in ledger if "source_observation_added" in r["labels"]]
        if len(ledger) != 6 or len(new) != 1 or len(earlier) != 5:
            continue
        assert not case["before_history"] and controls["111"]["selected"]
        assert [new[0]["row"]] == case["arriving_match_rows"] and new[0] not in earlier
        assert sorted(r["row"] for r in ledger) == sorted(case["after_history"])
        assert all(r["direction"] == "added" for r in ledger)
        assert len({r["production"] for r in ledger}) == 6
        assert len(case["facility_month_effects"]) == 6
        assert all((rows, tokens) == (1, 1) for _, _, rows, tokens in case["facility_month_effects"])
        examples += 1
    if examples < 2:
        raise ValueError("Insufficient coverage for the grouped history example")
    a, d = counts["added"], counts["removed"]
    assert prev["delivered_rows"] + a - d == counts["delivered_rows"]
    assert prev["qualified_tokens"] + flow["entered"] - flow["exited"] == counts["qualified_tokens"]
    files = "".join(f'<tr><td>{escape(i["file"])}</td><td><code>{i["sha256"]}</code></td></tr>'
                    for i in current["loaded"])
    verification = current["verification"]
    assert all(verification[key] for key in ("full_record_and_token_multisets_equal",
                                              "facility_summary_equal","change_multisets_and_witnesses_equal"))
    labels = attribution["overlapping_label_counts"]
    reported = labels["source_observation_added"]
    expanded = labels["historical_scope_expansion"]
    expired = labels["history_month_expired"]
    contracted = labels["historical_scope_contraction"]
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>February 2024 · Contract B release</title><style>
*{{box-sizing:border-box}}html{{background:#edf2ef;color:#162f2b;font:16px/1.52 "Segoe UI",Arial,sans-serif}}
body{{margin:2rem auto;max-width:57rem;padding:2.5rem 3rem;background:white;border-top:7px solid #216856}}
h1,h2,p,figure{{margin:0}} h1{{font:600 clamp(2rem,5vw,3.1rem)/1.16 Georgia,serif;margin:.4rem 0 .65rem}}
h2{{font:600 1.44rem/1.3 Georgia,serif;margin-bottom:.6rem}}p+p{{margin-top:.6rem}}
header p:first-child{{color:#246b57;font-weight:700}}section,details{{margin-top:1.65rem}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:.7rem;margin-top:1.25rem}}
.grid div{{padding:.8rem 1rem;background:#e9f2ed;border-left:3px solid #367b64}}strong.num{{display:block;font-size:1.8rem}}
table{{width:100%;border-collapse:collapse;margin:.7rem 0}}td,th{{padding:.48rem .4rem;text-align:left;border-bottom:1px solid #d0dbd5}}th{{font-size:.9rem}}
.bridge th,.bridge td{{font-size:1rem}}.bridge td{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
.bridge th{{font-weight:400}}.bridge .balance>*{{background:#e9f2ed;font-weight:700}}
.note{{border-left:3px solid #367b64;padding:.35rem 1rem;margin-top:1rem}}.grid div{{font-size:.93rem}}
code{{overflow-wrap:anywhere;font-size:.85em}}summary{{cursor:pointer;font-weight:650}}
footer{{margin-top:1.4rem;padding-top:1rem;border-top:1px solid #bacbc2;color:#3d5750}}
@media(max-width:650px){{body{{margin:0;padding:1.3rem}}.grid{{gap:.25rem}}.grid div{{padding:.55rem .35rem;font-size:.78rem;border:0}}strong.num{{font-size:1.28rem}}td,th{{padding:.35rem}}}}
@media print{{html{{background:white}}body{{margin:0;padding:1rem;border:none}}section,tr{{break-inside:avoid}}}}
</style><body><header><p>Espírito Santo · Medication authorizations · Contract B</p>
<h1>February 2024 delivery</h1>
<p>This monthly extract grew from <strong>{prev['delivered_rows']:,} to {counts['delivered_rows']:,} rows</strong>. Changes in eligibility affected earlier records as well as newly reported activity.</p></header>
<div class="grid"><div><strong class="num">{a:,}</strong>rows added</div>
<div><strong class="num">{d:,}</strong>rows removed</div>
<div><strong class="num">{a-d:+,}</strong>net change</div></div>
<section><h2>Reconciling January to February</h2>
<p>Contract B requires a selected procedure in three distinct production months out of six. When a source token qualifies, every active row for it within the window enters the delivery, including other procedures.</p>
<table class="bridge" aria-label="Changes in delivered rows"><thead><tr><th scope="col">What happened</th><td><strong>Rows</strong></td></tr></thead><tbody>
<tr class="balance"><th scope="row">January delivery · August–January</th><td>{prev['delivered_rows']:,}</td></tr>
<tr><th scope="row">Newly reported rows delivered</th><td>+{reported:,}</td></tr>
<tr><th scope="row">Earlier rows that became eligible</th><td>+{expanded:,}</td></tr>
<tr><th scope="row">August rows that aged out</th><td>−{expired:,}</td></tr>
<tr><th scope="row">Still-in-window rows that lost eligibility</th><td>−{contracted:,}</td></tr>
<tr class="balance"><th scope="row">February delivery · September–February</th><td>{counts['delivered_rows']:,}</td></tr>
</tbody></table>
<p>These four categories count each change once for this transition. The other {verification['unchanged_prior_occurrences']:,} rows carried over. Distinct tokens rose from {prev['qualified_tokens']:,} to {counts['qualified_tokens']:,} as {flow['entered']} entered and {flow['exited']} left.</p>
<div class="note"><p><strong>{expanded+contracted:,} of {a+d:,} changes involved earlier rows still inside the window.</strong>
Updating only newly reported and expired rows would give {prev['delivered_rows']:,} + {reported:,} − {expired:,} = {prev['delivered_rows']+reported-expired:,}. That file would omit {expanded:,} eligible rows and retain {contracted:,} ineligible ones.</p></div></section>
<section><h2>How a third month brought in earlier rows</h2>
<p>For {examples} newly qualifying tokens, the January delivery rule found two matching months. The February file and the new window together brought each to three. Neither change alone would have qualified them.</p>
<p>Each contributed one new match and five earlier rows. That accounts for {examples * 6} of the {a:,} additions, including {examples * 5} earlier rows already on file. Each token counted once in each of six facility and month groups and once across the entire delivery.</p></section>
<section><h2>Checks and limits</h2><p>The delivered records and distinct tokens matched independent SQL. Facility counts and the record of additions and removals reconciled. The ledger left {attribution['unresolved_occurrences']} of {a+d:,} changes unexplained. Other evidence labels can overlap.</p>
<p>This portfolio report illustrates a monthly review using real Brazilian SIA-AM files. The incremental experiment produced this delivery. Full rebuild remains the default. The data cannot establish individual identity, dispensing or why an administrator reported an observation.</p></section>
<details><summary>Input versions and contract identity ({len(current['loaded'])} processing files)</summary>
<p>Release <code>{root.name}</code>, predecessor <code>{prior['release_id']}</code>. Run <code>{escape(run)}</code>.
Contract B SHA-256 <code>{current['config_sha256']}</code>. Missing expected files total {len(current['missing_files'])}.</p>
<p>The selected principal procedure codes are {', '.join(current['config']['procedure_codes'])}. Multiple matches in one production month count once.</p>
<table><thead><tr><th>File</th><th>DBC SHA-256</th></tr></thead><tbody>{files}</tbody></table></details>
<footer>Counts cover authorization records and source tokens in the loaded files.</footer></body></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    content = render(args.run)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(content.encode("utf8"))
