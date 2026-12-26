# Which snapshot should you load?

**Sam Webb** · Claims Release Lab · Product notes

This monthly extract of medication authorizations is illustrative. It uses real public SIA-AM records from Espírito Santo, Brazil.

## Who qualifies and what comes back

Contract A requires at least two matching production months. Contract B requires three. A month counts once per usable source token if either selected levetiracetam code appears as the principal procedure. The window includes the reporting month and the preceding five months.

The processing file makes a row visible. Its production month places it in the window. Qualifying tokens bring in all active rows in that window, even earlier activity and other procedures. The data cannot confirm unique people or dispensing.

## February 2024 release note for Contract B

**3,297 rows · 504 tokens · September 2023 through February 2024**

The rule stayed the same. Compared with January’s 3,196 rows, **719 additions and 618 removals** raised the total by 101. February brought 549 new rows and made 170 earlier rows eligible. August aged out, removing 506 rows. Another 112 rows lost eligibility while still in the window.

**Coverage.** All 14 expected processing files through February were loaded.

**Accuracy.** The delivered records and distinct tokens matched independent SQL exactly.

**Use February for all six months of current analysis.** Keep January’s snapshot to reproduce January’s report. A removal can reflect expiry or lost eligibility without any deletion at the source.

## Why the stricter contract added more

| February | Months required | New rows | Earlier rows | Additions | Delivered |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 2 | 617 | 82 | 699 | 3,626 |
| B | 3 | 549 | 170 | 719 | 3,297 |

Each contract compares with its own January version. All 170 earlier rows added to B were already in January A. In February, B added 88 more earlier rows but 68 fewer new rows than A. That explains **20 more additions despite 329 fewer delivered rows** in this comparison.

Seven of B’s 48 entrants each brought in one new match and five earlier rows.

[Download the February report and open it locally](../reports/february-b.html) · [Delivery tables](DATA_DICTIONARY.md) · [February reconciliation](EVALUATION.md#february-reconciliation)

# Changing the delivery

## Illustrative advance notice for September 2023

Switching September from A to B would require three matching months instead of two, removing 430 rows for 80 tokens and adding none. If you switch, keep A to reproduce the earlier result and replace the April–September snapshot with B’s 2,615 rows.

## Why I kept the full rebuild

I expected reuse might speed up retrieval. In the pilot, incremental retrieval took 1.507 times as long as a rebuild. I then forecast **1.30–1.65** for the median of six incremental-to-full retrieval ratios across two contracts and three monthly transitions.

I required ratios of at most **0.80 for retrieval** and **0.90 for the complete release**. Every delivery had to match independent SQL on physical row occurrences and distinct tokens, retain provenance and reconcile changes and facility counts by month. Repeats had to be safe, interruptions had to preserve the last verified delivery and no update could require manual repair.

In January–March 2024, all six passed accuracy and reliability checks. Both speed criteria failed. The median ratios were **1.486 for retrieval** and **1.114 for the complete release**.

| February B medians over five runs per method | Full rebuild | Incremental |
| --- | ---: | ---: |
| Retrieval | 271 ms | 408 ms |
| Complete release | 2.057 s | 2.300 s |

Reusing 2,578 rows still meant checking state, updating matching months and retrieving 48 entrants’ histories. Both methods wrote all 3,297 rows, explained changes and verified the result.

**In hindsight**, cutting 271 ms of retrieval by 20% would save about 54 ms, or 2.6% of a 2.057 s release with other work fixed. The study found no evidence of a customer latency problem. I kept this incremental method experimental at this scale.

## Why I stopped before V3

An AI investigator could propose a rule for human review and testing on later months. Existing rules explained all 7,854 changes. Upstream intent remains unknown. I would reconsider for recurring unexplained changes or measurable manual work. **V3 was never built or tested.**

[Decisions](../DECISIONS.md) · [Frozen forecast](../experiments/v2/frozen/J4.txt) · [Evaluation and publication review](EVALUATION.md#publication-review)
