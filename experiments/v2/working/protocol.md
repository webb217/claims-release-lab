# V2 working pilot protocol

Use the twelve pinned 2023 ES AM files and the unchanged J2 configs and J3 reference SQL. Start each contract in June and advance through December. July–September are development transitions. The six timed workloads are September→October, October→November and November→December for A and B. Both methods use the same prior release, new snapshot, analytical clock and contract for each pair.

For each workload run one unscored pair, followed by five scored pairs. Alternate which method runs first, reversing the initial order across workloads. Start every measurement from the same immutable prior release in a separate output directory and a fresh two-thread DuckDB connection. Use prepared canonical files, a warm-up and the normal uncontrolled OS file cache. Exclude DBC decoding. Record the initial June build and state construction separately.

The primary retrieval timer starts before binding the current canonical rows and prior delivery. It ends when the complete ordered records and tokens are written to Parquet. Charge the incremental path for reading, maintaining and writing its reusable qualification state. The full comparator calls the V1 full retrieval function. Both produce the same customer products, change evidence, static explanations and independent verification. Record input checks, retrieval, explanation, verification, publication and end-to-end elapsed time separately. The total starts before input checks and ends after atomic publication.

Report median, min and max for each method and workload. The primary R is the median of six ratios, each the median incremental retrieval time divided by median full retrieval time. Also report total release ratios and logical reprocessing volumes. Logical row counts describe predicate inputs and materialized rows, not physical storage I/O. Exact token and full-row multiset equality is mandatory. Timed repetitions measure noise in these six workloads.

Working command: `.\.venv\Scripts\python.exe tools/v2_pilot.py`. The runner writes each invocation under a new run ID. No reserved prediction or adoption threshold is specified here.
