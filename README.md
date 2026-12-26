# Claims Release Lab

Healthcare data providers deliver different subsets of a common dataset to customers with distinct analytical requirements. When eligibility depends on activity across several months, a monthly refresh can add or remove historical records even if the customer’s rules haven’t changed.

I designed a configurable retrieval engine for monthly medication authorization extracts. It applies each customer’s selection criteria, produces a six-month snapshot and identifies the records added or removed since the previous delivery.

[Product notes (2-page PDF)](docs/PRODUCT_NOTES.pdf) · [Read online](docs/PRODUCT_NOTES.md) · [Delivery tables and SQL example](docs/DATA_DICTIONARY.md) · [Technical evaluation](docs/EVALUATION.md)

## What I set out to investigate

| Product question | Evaluation design |
| --- | --- |
| Can one retrieval engine support different customer requirements? | Change one eligibility rule while holding the source files and reporting period fixed. Compare the result with a separate delivery under the revised rule. |
| Can every change between deliveries be explained? | Keep the rules fixed, introduce successive source files and advance the reporting window. Reconcile every addition and removal to the underlying records. |
| Could reusing prior results shorten the release cycle? | Compare a full rebuild with an incremental update. Require identical records and measure both retrieval time and total release time. |

The project uses **1,067,973 medication authorization records** from Brazil’s public SIA-AM files for Espírito Santo. The customer requirements are illustrative. I used the 12 monthly files from 2023 for development and a pilot comparing the two retrieval methods. I reserved January–March 2024 to evaluate both methods on unseen data.

## 1. Isolating the effect of a configuration change

A **contract** specifies a customer’s delivery rules in a JSON file. Both contracts use the reporting month and the preceding five months. Only the eligibility threshold differs.

A source identifier called a **token** links records across months. The records cannot confirm that each token represents a unique person or that medication was dispensed.

For each token, a month counts once if an active record lists either of two levetiracetam codes as its principal procedure. [Contract A](configs/A.json) requires at least two matching months in the window. [Contract B](configs/B.json) requires at least three.

Once a token qualifies, the engine returns **all its active records in the window**, including other procedures and activity before the first match. Active records have no deletion flag in the source file.

To test [configuration test](experiments/v2/working/de7e12a789/controls.csv) whether an existing customer’s configuration could be changed without introducing discrepancies, the September 2023 delivery originally generated under Contract A was reconfigured to use Contract B’s eligibility criteria. The reporting period and underlying source files remained unchanged.

A September delivery had already been generated under Contract B as part of the regular monthly processing cycle. This provided a benchmark against which to verify the reconfigured delivery. Both extracts should contain identical records, regardless of their previous configurations.

| [September 2023](experiments/v2/working/de7e12a789/working_releases.csv) | Minimum matching months | Qualifying tokens | Records delivered |
| --- | ---: | ---: | ---: |
| Contract A | 2 | 470 | 3,045 |
| Contract B | 3 | 390 | 2,615 |

The configuration change triggered a full rebuild, removing 430 records associated with 80 tokens that no longer qualified. The resulting 2,615 records [matched the separate B delivery exactly](experiments/v2/working/de7e12a789/audit.json).

## 2. Reconciling successive monthly deliveries

For the monthly comparison, each contract stayed fixed. Starting with the December 2023 snapshots, the engine loaded one new file and advanced the window each month through March 2024. The processing file determines when a record becomes available. Its production month determines whether it falls within the window.

For each update, the change ledger had to explain every addition and removal. The [six comparisons](docs/EVALUATION.md#changes-across-six-deliveries) across two contracts and three months accounted for all 7,854 changes. Of those, **1,280 (16.3%)** involved earlier records still inside the window. February’s update under Contract B had the highest share at 21.1%.

### Contract B · January to February 2024

January’s delivery covered August through January. February’s covered September through February. Counting only the [five shared months from September through January](docs/DATA_DICTIONARY.md#verify-the-five-month-counts) yields **2,690 records in January’s snapshot and 2,748 in February’s**.

Tokens that gained a third matching month brought earlier records into the delivery. Other tokens fell below the threshold when August left the window, so their September–January records dropped out.

| Change in the full six-month delivery | Records |
| --- | ---: |
| January delivery | 3,196 |
| Newly reported records delivered | +549 |
| Earlier records that gained eligibility | +170 |
| August records that aged out | −506 |
| Earlier records that lost eligibility | −112 |
| **February delivery** | **3,297** |

Simply adding the new records and dropping August would have produced 3,239 records. The shortfall of 58 would have concealed **282 incorrect inclusion decisions**. That shortcut would have omitted 170 eligible records and retained 112 ineligible ones.

To update the analysis through February, replace the entire six-month snapshot. To reproduce January’s report, use the archived January delivery.

[February release report (download HTML and open locally)](reports/february-b.html) · [Why B added 20 more records than A while delivering 329 fewer](docs/PRODUCT_NOTES.md#why-the-stricter-contract-added-more)

## 3. Evaluating incremental retrieval

The original engine rebuilt each monthly snapshot from source. In the development data, [2,813 of Contract A’s 3,471 December 2023 records](experiments/v1/70537cbf3bfb_6475147b6caf/releases.csv) had already appeared in November. That overlap led me to test whether reusing prior results would reduce processing time.

The incremental method updates the matching months saved for each token. It reuses records that remain eligible and retrieves all available records in the window for newly qualifying tokens. Both methods produce a complete snapshot. Each had to match an [independent SQL calculation](sql/v1_reference.sql) on every record and distinct token.

I initially expected reuse to speed up retrieval. In a [pilot comparing both methods on the October–December 2023 updates](experiments/v2/working/de7e12a789/result.json), incremental retrieval took 50.7% longer. Based on that result, I expected the slowdown to persist.

Before opening the 2024 files, I [recorded my forecast and the minimum time savings required to switch](experiments/v2/frozen/J4.txt). I set separate thresholds for retrieval and the complete release, which also includes explaining changes, verifying outputs and publishing locally.

| Incremental vs. full rebuild | Forecast | Required for adoption | [Jan–Mar 2024 result](experiments/v2/results/original/summary.csv) |
| --- | ---: | ---: | ---: |
| Retrieval | 30–65% longer | At least 20% shorter | 48.6% longer |
| Complete release | No forecast | At least 10% shorter | 11.4% longer |

Each [timing result](docs/EVALUATION.md#frozen-speed-forecast-and-original-results) uses the median of six incremental-to-full time ratios, one for each contract and monthly update.

**I kept the full rebuild as the default.** All six updates passed the accuracy and reliability checks, but incremental retrieval took longer in every comparison. The full rebuild still provides a file of additions and removals.

[Product decisions](DECISIONS.md) · [Why I deferred an AI investigator](docs/PRODUCT_NOTES.md#why-i-stopped-before-v3)

## Reproduce from public sources

Use Windows PowerShell, 64-bit Python 3.13 and `curl.exe` with FTP access. Start in a fresh checkout or extracted ZIP at a short, writable path. Keep assertions enabled. The following commands install the [pinned dependencies](requirements.txt) from PyPI and fetch the 15 pinned DATASUS files through March 2024. Stop on a download or version error. Keep generated files private.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip --isolated install --disable-pip-version-check --no-cache-dir --index-url https://pypi.org/simple -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe tools/export_replay.py --refetch
```

### Default full rebuild

The [full rebuild](tools/v1_release.py) produces monthly extracts under both contracts for June through December 2023. The first delivery in each series compares against an empty extract. Each subsequent delivery compares against the previous month under the same contract. The test command runs the [accuracy tests](tests/test_v1.py) and [transition tests](tests/test_v2.py).

```powershell
.\.venv\Scripts\python.exe tools/v1_prepare.py
.\.venv\Scripts\python.exe -m pytest -q --junitxml=private/regression.xml
.\.venv\Scripts\python.exe tools/v1_release.py --from-month 2023-06 --month 2023-12
```

In the printed run directory, open the folder for the month and contract you need, such as `202309-B`. Check `release.json` for file coverage and verification before loading the snapshot. The [delivery tables](docs/DATA_DICTIONARY.md) describe all six files in each of the 14 deliveries.

### Separate incremental experiment

[Replay January–March 2024, inspect the explanation ledger and regenerate the February report](docs/EVALUATION.md#incremental-experiment). Both methods in this comparison generate detailed explanations. The standard rebuild above provides a change file and a simpler summary. This replay uses previously scored data. The adoption decision rests on the [original evaluation](experiments/v2/results/original/score.json).

### Cached alternative

[Offline setup with matching wheels and DBC files](docs/EVALUATION.md#cached-setup) · [Public integrity manifest](PUBLIC_MANIFEST.json)

The repository omits microdata. With matching inputs you can check new outputs against independent SQL. Exact comparison with the original deliveries requires the private archive.

I used Codex to implement the software, execute the evaluation and prepare the documentation.
