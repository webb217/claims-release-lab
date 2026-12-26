# Evaluation · exact delivery passed, incremental adoption criteria failed

The evaluation tested whether reusing prior deliveries would save enough time to justify maintaining state. The 2023 pilot informed my forecast. I used the original January–March 2024 evaluation to choose the default. Later runs use already-scored inputs. This portfolio study established no customer-facing latency problem.

Sam Webb defined the delivery rules, reviewed cases and recorded the [product decisions](../DECISIONS.md), [forecast and acceptance criteria](../experiments/v2/frozen/J4.txt). Codex implemented the software, ran the evaluation and prepared the documentation. A [separate Codex reviewer](#independent-review) wrote the reference SQL.

The evaluation covered both contracts across three successive transitions. **Six of six deliveries had zero missing or extra physical row occurrences and zero missing or extra distinct tokens.** Differences were tested in both directions with `EXCEPT ALL`. Full provenance, changes and facility/month summaries also reconciled. [Release checks](../experiments/v2/results/original/checks.json) · [Independent SQL](../sql/v1_reference.sql)

## What was tested

- **V1.** Twelve processing files contained 846,308 physical rows. Verification used an independent DBF reader on all 51 native fields, row flags and source positions, followed by independent qualification and delivery SQL. Both rebuilds agreed across 14 deliveries each. The initial development cursor failure was repaired before those runs. The 2023 data contained 74 rows with earlier production than processing. Inactive rows, unusable tokens and byte-identical native-row duplicates were unobserved there. [V1 comparisons](../experiments/v1/70537cbf3bfb_6475147b6caf/comparison.json) · [Per-file accounting](../experiments/v1/70537cbf3bfb_6475147b6caf/partitions.csv)
- **V2 working pilot.** Fourteen working releases, three controlled source/clock/configuration comparisons, six warm-up pairs and 30 timed pairs. The six workload retrieval ratios ranged from 1.318 to 1.560. Aggregate R was 1.507 and total-release ratio 1.120. My initial expectation of faster retrieval proved wrong. [Pilot score](../experiments/v2/working/de7e12a789/result.json) · [Controls](../experiments/v2/working/de7e12a789/controls.csv)
- **V2 reserved test.** Fifteen loaded processing files through March contained 1,067,973 physical observations, including 221,665 from the three new partitions. Each contract started from its verified December delivery. No retained update needed fallback or manual repair. [Raw reconciliation](../experiments/v2/results/original/preparation.json) · [Reliability and attribution](../experiments/v2/results/original/checks.json)

### September control

The [pilot procedure](../tools/v2_pilot.py) kept the September reporting month and files fixed. Moving from [A](../configs/A.json) to [B](../configs/B.json) raised the minimum from two matching months to three. This [contract-only test](../experiments/v2/working/de7e12a789/controls.csv) deliberately triggered a full rebuild. It removed 430 rows for 80 tokens and added none. The result matched the [separate September B delivery](../experiments/v2/working/de7e12a789/working_releases.csv) exactly, with 2,615 rows for 390 tokens. See [the equality check](../experiments/v2/working/de7e12a789/audit.json). This control is separate from the [six monthly transitions](#changes-across-six-deliveries).

### Coverage and interruption tests

With February 2023 withheld from June, the [basic rebuild test](../tests/test_v1.py) (`test_partial_source_is_accounted_and_reference_checked`) reported partial coverage and matched SQL on the loaded files. With no files it stopped. The [transition test](../tests/test_v2.py) (`test_contract_and_removed_partition_fall_back`) rebuilt B with the same file withheld, then recovered the original row count after restoration.

**Proposed customer policy.** Hold an incomplete delivery, retain the last complete version, notify the recipient and reconcile the replacement. The software does not enforce that hold.

Two [checks outside the timers](../tools/v2_test.py) covered each of the six experimental updates. Repeating the same month, contract, configuration and file inventory with intact saved state returned the same release directory without changing the current pointer. In a separate attempt, the test raised an exception after verification and receipt creation, immediately before local publication. The previous pointer, receipt and all listed product hashes stayed intact. This monthly replay did not demonstrate an unattended daily service.

## Frozen speed forecast and original results

R is the median of six workload ratios. Each workload ratio divides the median incremental retrieval time by the median full time across five runs per method. The total-release ratio uses the same calculation on total times. Each workload excluded warm-up pair zero, then alternated method order over five pairs on the same prepared inputs. Each execution began with the same immutable predecessor in a fresh directory and database connection. Input decoding was outside both retrieval timers. Retrieval includes materializing complete deliverables and, for incremental, maintaining qualification state. Total release includes input checks, summary, ledger, explanation, verification and publication. [Frozen protocol](../experiments/v2/frozen/protocol.md) · [All 72 execution timings](../experiments/v2/results/original/trials.csv)

Both timed methods in 2024 produced complete deliveries, facility summaries, change ledgers and explanations. The [default 2023 rebuild](../README.md#default-full-rebuild) writes a simpler summary and change file. The [February HTML report](../reports/february-b.html) is rendered separately. Neither timed method used the hypothetical shortcut below.

| Workload | Full retrieval median [min–max], s | Incremental median [min–max], s | Retrieval ratio | Total-release ratio |
| --- | ---: | ---: | ---: | ---: |
| Jan A | .337 [.296–.368] | .423 [.394–.437] | 1.255 | 1.004 |
| Jan B | .293 [.263–.301] | .429 [.419–.494] | 1.464 | 1.184 |
| Feb A | .271 [.259–.381] | .454 [.419–.460] | 1.676 | 1.162 |
| Feb B | .271 [.241–.293] | .408 [.370–.433] | 1.508 | 1.118 |
| Mar A | .315 [.280–.342] | .431 [.379–.445] | 1.366 | 1.092 |
| Mar B | .286 [.277–.309] | .434 [.378–.494] | 1.519 | 1.111 |

**Frozen forecast 1.30–1.65, actual 1.486.** January A and February A fell outside that interval individually. The forecast applied to the aggregate. The adoption rule also required retrieval R ≤0.80 and total-release ratio ≤0.90. Actual total-release ratio was 1.114. Neither speed condition passed. The six related workloads and repeated timings are limited case evidence. OS file caches were uncontrolled. [Original score](../experiments/v2/results/original/score.json) · [Workload medians and tails](../experiments/v2/results/original/summary.csv)

**Where time went.** Full/incremental explanation medians ranged from .312–.418/.309–.446 s. Verification medians ranged from 1.064–1.291/1.217–1.292 s. Original test preparation took 40.378 s. The separate pilot initial A/B state builds took .334/.300 s for retrieval and 1.596/1.520 s through publication. February B reused 2,578 rows, reconstructed 48 newly eligible token histories and wrote all 3,297 delivered rows. The incremental method had to validate and update saved matching months, merge history and write a complete delivery. In February B, median retrieval took 271 ms for full rebuild and 408 ms for incremental. The corresponding complete releases took 2.057 s and 2.300 s. These are medians across five timed runs per method. Peak working set for the combined process was 366.6 MiB. Per-method memory and production-scale performance were unmeasured. [Method timings](../experiments/v2/results/original/summary.csv) · [Workload volumes](../experiments/v2/results/original/releases.csv) · [Process memory](../experiments/v2/results/original/process_memory.json)

## February reconciliation

The reconciliation checked [delivery totals](../experiments/v2/results/original/releases.csv) and [ledger counts](../experiments/v2/results/original/checks.json) against the original physical rows and independent results. It counted the distinct qualifying production months from the loaded records and compared the two complete delivery sets for each contract, preserving file version and row position.

| Contract | January | Newly reported | Earlier rows gaining eligibility | Aged out | Earlier rows losing eligibility | February |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 3,554 | +617 | +82 | −557 | −70 | 3,626 |
| B | 3,196 | +549 | +170 | −506 | −112 | 3,297 |

For each addition, the check determined whether its physical file was new in February or whether its token newly qualified for history already on file. For each removal, it determined whether production fell in August or the row remained in the new window after the token lost eligibility. Every changed occurrence met exactly one of these four conditions in this comparison. Other ledger labels overlap. Summing every label would double-count changes.

For B, adding only newly reported rows and dropping August gives 3,196 + 549 − 506 = 3,239. The missing 170 and excess 112 explain a shortfall of 58 rows and 282 wrong inclusion decisions. The [five-month counts](DATA_DICTIONARY.md#verify-the-five-month-counts) of 2,690 and 2,748 agree with both facility summaries. Matching on file hash and physical row position placed all 170 earlier additions to B in January A. The [comparison](PRODUCT_NOTES.md#why-the-stricter-contract-added-more) uses each contract’s own prior delivery. Seven of B’s 48 entrants account for 35 earlier additions and seven newly reported ones.

## Changes across six deliveries

This retrospective count uses [additions and removals](../experiments/v2/results/original/releases.csv) and [prior balances and labels](../experiments/v2/results/original/checks.json). Each ending balance equals prior rows plus additions minus removals. Gains and losses below count only previously observed rows still in the window, once per delivery. The denominator is additions plus removals. The contracts overlap.

| 2024 | Prior | Added | Removed | End | Earlier gains | Earlier losses | Earlier / changes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Jan A | 3,471 | 711 | 628 | 3,554 | 140 | 117 | 257 / 1,339 |
| Jan B | 3,086 | 619 | 509 | 3,196 | 126 | 63 | 189 / 1,128 |
| Feb A | 3,554 | 699 | 627 | 3,626 | 82 | 70 | 152 / 1,326 |
| Feb B | 3,196 | 719 | 618 | 3,297 | 170 | 112 | 282 / 1,337 |
| Mar A | 3,626 | 758 | 667 | 3,717 | 117 | 77 | 194 / 1,425 |
| Mar B | 3,297 | 674 | 625 | 3,346 | 114 | 92 | 206 / 1,299 |

Across the six deliveries, 749 earlier gains plus 531 earlier losses accounted for **1,280 of 7,854 changes (16.3%)**. February B had the highest share at **282 of 1,337 (21.1%)**. To check the numerator, use only `historical_scope_expansion` and `historical_scope_contraction` in each release’s `overlapping_static_labels`.

## Attribution, limits and test integrity

The before/after union contained 3,351 contract-transition/token entries, including 3,240 with a changed occurrence. The ledger accounted for all 4,180 additions and 3,674 removals. Source-only and clock-only controls had zero membership contradictions against the reference. Zero computational changes required abstention. The evidence cannot answer why activity was entered upstream, whether medication was dispensed, or what care occurred elsewhere. No evidence measured customer adoption or analyst time saved. [Case inventory](../experiments/v2/results/case_inventory.csv) · [Release checks](../experiments/v2/results/original/checks.json)

Development and pilot selection used working data. The source directory and sizes were known before the January–March evaluation. Outcomes stayed unopened until after checkpoint `3aaa903`. The plan was verified at 19:27:53 UTC before the first reserved transfer at 19:28:04 UTC. The original test was archived before case selection. Subsequent case review and reproduction used already-scored data. The original evaluation had no post-access repair or replacement. Public test and presentation changes came after scoring. The inventory includes April–June filenames. Those inputs remain unopened. I declined V3 before any investigator run, candidate or test. [Product rationale](PRODUCT_NOTES.md#why-i-stopped-before-v3) · [Freeze](../experiments/v2/frozen/checkpoint.json) · [Version pins](../experiments/v2/results/source_versions.json) · [Archive receipt](../experiments/v2/results/archive.json) · [Decision record](../DECISIONS.md)

## Publication review

Review confirmed that 13 formatted references and eight additional numerical positions could lead to individual public records. I kept the original experiment private. This edition uses grouped examples and source-backed tests. The [manifest](../PUBLIC_MANIFEST.json) identifies the public derivatives. With matching inputs a reviewer can check fresh outputs against SQL. Direct comparison with the historical records requires the private archive.

## Reproduction

Start with [the public download and full rebuild](../README.md#reproduce-from-public-sources). Windows PowerShell, 64-bit Python 3.13 and FTP-capable Windows curl are required for the documented online route. The original machine used Python 3.13.17 and DuckDB 2.0.1. The wrapper verifies the edition and downloads [12 working files](../data/v1_manifest.json) and [three evaluation files](../experiments/v2/results/source_versions.json) from the [DATASUS distribution service](https://datasus.saude.gov.br/transferencia-de-arquivos/). The 2023 rebuild uses only the working files. A blocked FTP connection, missing file or changed bytes can prevent reproduction. Stop on errors. Never substitute another revision.

Each completed rebuild saves `records.parquet`, `tokens.parquet`, `changes.parquet`, `facility_month.csv`, `report.html` and `release.json` per contract and month. The basic 2023 command does not create the experimental explanation ledger. Keep all local evidence and test logs private.

## Incremental experiment

After completing the README commands, run this separate comparison of the full and incremental methods for January–March 2024.

```powershell
.\.venv\Scripts\python.exe tools/export_replay.py --replay
```

Use the identifier printed after `Scored`. The new timings and release list are under `experiments/v2/results/<run>/`. Find the `202402-B` release ID in `releases.csv`. Its private `ledger.jsonl` records one change per occurrence. The following commands locate it and regenerate the offline customer report.

```powershell
$run = Read-Host 'Enter the new run ID including replay-'
$release = Import-Csv "experiments/v2/results/$run/releases.csv" | Where-Object { $_.workload -eq '202402-B' }
Get-Item "private/v2test/$run/B/releases/$($release.release_id)/ledger.jsonl"
.\.venv\Scripts\python.exe tools/customer_report.py --run $run --output private/reproduced-customer.html
```

Open `private/reproduced-customer.html` locally. The wrapper rebuilds December starting states and checks logical fingerprints for records, tokens and matching months. It compares new deliveries with independent SQL and compares counts with the archived release totals. Run and release IDs differ. Timings depend on the machine.

The [2023 pilot](../experiments/v2/working/de7e12a789/trials.csv) used a separate [protocol](../experiments/v2/working/protocol.md). To repeat it after preparation, run `.\.venv\Scripts\python.exe tools/v2_pilot.py`. Keep generated runs private. [Incremental engine](../tools/v2_release.py) · [Explanations](../tools/v2_explain.py) · [Timing harness](../tools/v2_test.py)

## Cached setup

If you have the exact inputs, start a fresh checkout. Set `$wheelhouse` to a directory with the nine matching Windows wheels and `$cache` to the 15 compressed DBCs by filename or to an evidence workspace with the pinned directory structure. Use these commands instead of the public setup, then continue with the [default full rebuild](../README.md#default-full-rebuild).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --disable-pip-version-check --no-index --find-links $wheelhouse -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe tools/export_replay.py --cached $cache
```

## What can be checked independently

- Recalculate both original timing ratios from the supplied trials. Check the [forecast and acceptance criteria](../experiments/v2/frozen/J4.txt), [protocol](../experiments/v2/frozen/protocol.md), [original result](../experiments/v2/results/original/score.json) and [historical fingerprints](../experiments/v2/frozen/plan.json). A replay uses previously scored data.
- The [earlier cached verification](../experiments/package/reproduction.json) preceded this public edition. It measured 1.520 retrieval and 1.086 total, passed 19 tests and compared 14 working and six reserved deliveries with retained private products. The receipt omits its individual case section. The pilot audit also omits example selections. Repeating those historical file comparisons requires the private archive.
- [Public edition 2](../PUBLIC_MANIFEST.json) binds 62 payload files. Git and the packaged checksum list cover the manifest. The verifier checks the original plan, source pins, archive receipt and eight original result files. **20 of 23** frozen files match directly. The public copies of `J4.txt`, `tests/test_v2.py` and `tools/v2_inspect.py` replace private examples, named cases or automatic case selection. The separately sealed `tools/v2_test_archive.py` also drops automatic case selection. All four have explicit historical and public hashes. The frozen protocol’s “unedited” statement and `freeze_commit` in replay receipts refer to the historical archive. The public wrapper verifies the declared derivatives. The original Git-only freeze and archive commands require private history and products.
- Installation and code checks depend on a trusted copy of the edition. The [allowlisted ZIP builder](../tools/package_export.py) verifies the manifest before packaging. `* -text` preserves file bytes across Git line-ending settings. After changing tracked files, expect verification to stop.

## Independent review

The following evaluator design note comes from the separate Codex review context. The saved comparisons and raw reconciliation supply the accuracy evidence.

The Codex reviewer wrote `sql/v1_reference.sql` from the supplied written contract, input schema and SIA-AM source semantics before seeing production code, data or results. This receipt covers the interpretation and evaluator design. Artifact grading requires the comparisons below.

The caller supplies one analytical month on its first day, a minimum of two distinct months for A or three for B, and the exact basket `0604500092`, `0604500106`. The SQL enumerates six `AP_CMP` months ending at that clock. Observations of either basket code count toward the same threshold. Multiple observations in one month count once toward qualification. An active in-window row for a qualifying byte token is delivered even when its procedure lies outside the basket or its month precedes qualification. Every delivered physical occurrence carries its original file hash, row number and full record bytes. Output order has no meaning.

The caller must identify the ES SIA-AM file inventory used in each run. The clock alone cannot establish complete source coverage. Missing file periods limit the evidence for qualification. Tokens represent opaque source identifiers, and observations describe authorization administration. Neither establishes an individual's clinical history, receipt of medication or adherence.

### Grading the run

1. Independently reconcile the loaded inventory and parser output to original bytes. Check file identities, file-level physical record counts, one-based row positions, deletion markers, raw record bytes and native token slices, including every excluded occurrence and its reason. Check production and processing month fields independently against the raw layout. A shared parsing error can make both evaluators agree.
2. Confirm the actual saved basket, threshold, analytical month and file hashes for each run. Compare the delivered token relations in both directions, including multiplicity. Compare the full record projections in both directions with `EXCEPT ALL` or an equivalent exact multiset comparison. Preserve any differing rows privately. Matching totals alone cannot grade an output.
3. Recompute reported counts from the actual delivered rows, with grouping keys and denominator matching the reporting contract. Reconcile any case explanation to the complete qualifying month evidence, delivered provenance and applicable exclusions. Log any unsupported case as unobserved and report coverage gaps separately.

Token usability and the DBF deletion marker are supplied classifications. Their interpretation must be checked against raw evidence. In particular, the same native token should receive consistent token-usability classification under the same rule. The reference makes no additional normalization or identity inference.
