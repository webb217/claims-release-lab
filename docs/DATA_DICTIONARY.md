# Delivery tables and source fields

Open the folder for one month and contract in the [default rebuild](../README.md#default-full-rebuild). Check coverage and verification in `release.json` first. Load **`records.parquet` as a complete replacement** for the current analysis. Keep prior versions to reproduce earlier reports. Appending the snapshot would count retained rows twice.

## Six files in each default delivery

The run, month and contract identify the delivery. Keys below are within that delivery. Keep the generated files private.

### `release.json` and `report.html`

- **`release.json`** holds one JSON object. Check `month` and `contract` (text), `config` (object), `config_sha256` (text) and the inclusive `start` and exclusive `end` (YYYYMM strings). `comparison` names the prior folder or the initial empty comparison. `loaded` lists file versions. `counts` holds integer totals and `timings_s` holds durations in seconds.
- Check `coverage` (text) and `missing_files` (array) separately from `verification`. Look for `true` on `full_record_and_token_multisets_equal`, `change_multisets_and_witnesses_equal` and `facility_summary_equal`. Matching SQL on the available files can still mean partial coverage.
- **`report.html`** is one UTF-8 summary page for that month and contract. Use it to review the rule, totals, changes and coverage. Use the JSON receipt to confirm verification. The [February HTML report](../reports/february-b.html) is a separate retrospective report.

### `records.parquet` and `tokens.parquet`

- **`records.parquet`** has one row per delivered physical occurrence. The key is `file_sha256` (VARCHAR) plus `source_row` (BIGINT). It contains `raw_record` (BLOB), `active` (BOOLEAN), `token_status` (VARCHAR) and 51 native fields. Keep `AP_CNSPCN` as BLOB and the other 50 as VARCHAR to preserve codes and leading zeros.
- **`tokens.parquet`** has one column and one row per qualifying token. The key is `AP_CNSPCN` (BLOB). Count rows here for the release-wide token total. Join on the unmodified bytes to find all observations for each token.

### `changes.parquet` and `facility_month.csv`

- **`changes.parquet`** has one row per added or removed occurrence. The first delivery for each contract in a run compares against empty output, even if the run covers only one month. All delivered rows then count as additions. Later deliveries compare with that contract’s predecessor in the run.
- The comparison pairs equal `raw_record` bytes (BLOB) by `occurrence` (BIGINT), a one-based rank within identical bytes ordered by file hash and row position on each side. This preserves repeated copies. To trace a change, use `direction` (VARCHAR) and the physical key. Join `file_sha256` (VARCHAR) and `source_row` (BIGINT) to the **current** records for `added` and to the **predecessor** for `removed`. A removal alone does not establish a source deletion.
- **`facility_month.csv`** has one row per reporting facility and production month. Read the key `AP_CODUNI` and `AP_CMP` as text. Read `source_rows` and `distinct_tokens` as integers. Sum row counts for a total. A token can appear at more than one facility or in more than one month, so adding group token counts can count it repeatedly.

## Verify the five-month counts

These are Contract B row counts for the production months shared by both snapshots. Summing `source_rows` across facilities by `AP_CMP` in each CSV gives the same counts as the records.

| Production month | January 2024 delivery | February 2024 delivery | Change |
| --- | ---: | ---: | ---: |
| September 2023 | 544 | 533 | −11 |
| October 2023 | 569 | 560 | −9 |
| November 2023 | 557 | 558 | +1 |
| December 2023 | 527 | 566 | +39 |
| January 2024 | 493 | 531 | +38 |
| **Five months** | **2,690** | **2,748** | **+58** |

The default run ends in December 2023. For these two snapshots, use the [January–March replay](EVALUATION.md#incremental-experiment). Find the `202401-B` and `202402-B` entries in the new run’s `releases.csv`. For each, use `private/v2test/<run>/B/releases/<release_id>/records.parquet` relative to the checkout. Pass those paths as strings to DuckDB’s Python call `duckdb.execute(sql, [january_path, february_path]).fetchall()` with the SQL below. Bind January first and February second.

~~~sql
WITH deliveries AS (
    SELECT '2024-01' AS snapshot, AP_CMP FROM read_parquet(?)
    UNION ALL
    SELECT '2024-02' AS snapshot, AP_CMP FROM read_parquet(?)
)
SELECT snapshot, count(*) AS source_rows
FROM deliveries
WHERE AP_CMP BETWEEN '202309' AND '202401'
GROUP BY snapshot
ORDER BY snapshot;
~~~

Add the 506 August rows to 2,690 for January’s full 3,196. Add the 549 February rows to 2,748 for February’s full 3,297. The [reconciliation](EVALUATION.md#february-reconciliation) explains why the shared months gained 58 rows overall.

## Experimental ledger

The paired experiment adds `ledger.jsonl` beside the delivery files. Each JSON line describes one changed occurrence, identified within the release by direction and physical row reference. The occurrence rank is an integer. The evidence, qualification and history labels are arrays. Count the change once even if several labels apply. The default rebuild supplies the change file without this [explanation step](../tools/v2_explain.py).

## Source fields

One physical row is one observation in a monthly ES APAC de Medicamentos processing file. A recurring authorization can generate several observations. The source does not establish a unique clinical encounter, a dispense, a complete patient history or the upstream reason for a change. The original 51 fields travel with delivered records. The fields used in this extract are listed below.

| Field | Use and interpretation |
| --- | --- |
| `AP_CNSPCN` | Opaque 15-byte source token. Exact equality groups observations across procedures and months. In the first seven files, 15,251 of 77,448 usable tokens occurred under multiple principal procedures. One token per person is unverified. |
| `AP_PRIPAL` | Ten-character principal procedure, including leading zeros. The basket is `0604500092` (levetiracetam oral solution, 100 mg/mL, 150 mL bottle) and `0604500106` (250 mg tablet). These administrative codes select activity. |
| `AP_CMP` | Production or service competence, YYYYMM. Used for qualification, delivery and facility/month summaries. |
| `AP_MVM` | Processing or movement competence, YYYYMM. The loaded processing partitions determine which observations are visible. A late row keeps its original production month. Original public release dates are unknown. |
| `AP_CODUNI` | Reporting establishment’s seven-character CNES code. Grouped with production month for downstream counts. |
| `AP_AUTORIZ` | APAC authorization number. It can recur. Used for interpretation, outside the qualification and row-identity rules. |
| DBF row flag and token status | A space in the row flag means active and an asterisk marks deletion. Only active observations with usable tokens can qualify and be delivered. A token consisting solely of spaces/NULs or a single repeated byte is excluded. Raw positions and exclusion reasons remain in source accounting. |
| File SHA-256 and source row | Exact DBC version and one-based physical row. These fields stay in private evidence. This identifies a physical observation in a version. Logical identity across replacements is unknown. |

**Window and grain.** For a February 2024 release the bounds are September 2023 inclusive and March 2024 exclusive. Count each distinct month containing an active basket match once per usable token. A requires two such months, B three. Return every active row for those tokens within the same window and loaded ES medication files. Earlier in-window months and other codes are included. Missing processing files mean partial coverage.

[Source dictionary and acquisition details, including technical report §§3.1–3.4.2](../data/manifest.json) · [Contract A](../configs/A.json) · [Contract B](../configs/B.json) · [Retrieval](../tools/v1_release.py) · [Independent reference SQL](../sql/v1_reference.sql) · [Accuracy tests](../tests/test_v1.py) · [Transition tests](../tests/test_v2.py)
