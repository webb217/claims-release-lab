# User decisions and predictions

These are excerpts from the original decision record, approved on December 25, 2026. Brackets indicate withheld case material. Execution instructions are omitted. Historical checkpoints refer to a private repository. The [forecast](experiments/v2/frozen/J4.txt) preserves the prediction, reasons, thresholds and correctness requirements as written.

## J1 · Source scope

Includes the subsequently approved source explanation.

Packet and evidence I checked: J1 source qualification, packet revision 1 (December 24, 2026). [Source locator withheld.] I approve the proposed source inventory, period split, and counts-only scope.
My understanding of the source and its limits:

I approve the Espírito Santo SIA-AM medication authorization files for this counts-only analysis. Each source row reports a principal procedure code (`AP_PRIPAL`), a production month (`AP_CMP`), and a processing month (`AP_MVM`). Across the seven files examined, 15,251 of 77,448 usable source tokens (19.7%) appeared under more than one principal procedure code. This supports grouping records by the native token (`AP_CNSPCN`) across procedures and months.

The proposed rule qualifies a token by counting distinct production months with a selected procedure code. Once a token qualifies, its six-month history includes every observed AM row for that token in the loaded files and window, including rows with other procedure codes. Each physical row retains its source-file and row-position provenance.

I interpret the results as counts of reported authorization records and distinct source tokens. The analysis covers medication authorizations within the loaded ES files. It cannot establish dispensing, adherence, a complete outpatient history, or a one-to-one correspondence between tokens and people.

## J2 · Qualification and delivery

Configs and cases I checked: J2 packet revision 1, configurations configs/A.json and configs/B.json at Git checkpoint 9d5439a. [Two case references withheld.] For the additional case, I reviewed the June and July outcomes under both configurations and their agreement with the independent calculation.

The qualifications and history behavior I intend is: to use repeated medication authorization activity to select source tokens for a monthly extract. For each usable AP_CNSPCN token, I count the distinct production months (AP_CMP) in which either 0604500092 or 0604500106 appears as the principal procedure. The window includes the reporting month and the preceding five calendar months. Multiple matching rows in one month count once. Contract A requires at least two matching months, and Contract B requires at least three.

Once a token qualifies, I want every observed active medication authorization row for that token within the same six-month window and loaded Espírito Santo SIA-AM files. The procedure basket determines which tokens qualify. The delivered history includes other procedure codes and earlier in-window rows, even if they precede the first basket match. Each physical row retains its source-file version and row position, including repeated copies.

I interpret the result as a count of source tokens and authorization records within the available files. Unusable tokens remain accounted for at the source, and missing files mean partial coverage. The extract supports analysis of reported authorization activity. It cannot establish diagnosis, dispensing, adherence, or complete patient history.

## J3 · Accept full rebuild and test reuse

Decision J3: ACCEPT_V1_AND_PILOT_V2.
Evidence I checked: I compared fresh run 55839cd5048b with J3 packet run 70537cbf3bfb. All 14 deliveries matched the independent SQL and the packet run on exact token sets and physical rows. [Boundary example withheld.]
The specific improvement worth testing is: V1 rebuilds the six-month history each month. December A considered 436,127 in-window rows and delivered 3,471 rows, of which 2,813 were already in November’s delivery. I want to test whether V2 can safely reuse prior output and explain which rows were added or removed as new records arrive and older months expire.
My provisional expectation and reason: I expect selective recomputation may reduce retrieval time. I’m less certain it will shorten the whole release. Only 19 of November A’s 522 qualifying tokens kept their entire history unchanged in December, and verification took longer than retrieval. I want the working pilot to measure both times while checking every delivered row against the full calculation.
Authorize one conservative incremental path and deterministic explanations.
## J4 · Freeze the forecast

Decision J4: FREEZE_AND_TEST_V2.

Pilot evidence I checked: Working pilot run de7e12a789. [Individual examples withheld for publication.] I checked both cases against the physical change ledger and the facility/month counts.

My prediction for reserved-test R is 1.30 to 1.65. R is the median across the six contract and transition combinations of median incremental retrieval time divided by median full-rebuild retrieval time.

My reason: The working pilot measured R at 1.507. The six workload ratios ranged from 1.318 to 1.560. I expect comparable source volumes and qualification changes under the same timing protocol. I rounded the observed low end down to 1.30. For the upper end, adding 40 milliseconds to each incremental median while holding full-rebuild times fixed would raise R to 1.650.

My criterion for adopting incremental as default: All correctness and reliability checks must pass, retrieval R must be at most 0.80, and the median total-release ratio must be at most 0.90 across the same six workloads. Total release time includes explanation, verification and publication. Every reserved transition must complete without manual state repair. Repeating a completed release must be safe, and an interrupted update must preserve the last verified delivery. If any criterion fails, retain full rebuild as the default.

Correctness requirement: Zero record-multiset and distinct-token differences against the independent reference for every release. Each physical row occurrence must retain its source provenance. The change ledger and facility/month row and token counts must reconcile exactly.

## J5 · Choose the default and stop development

Decision J5: NO_JUSTIFIED_V3_OPPORTUNITY.

Accepted default retrieval engine: Full rebuild. I accept incremental retrieval as correct and retain it as a measured experiment.

Evidence I checked and reason: All six reserved deliveries matched the independent reference exactly on physical row occurrences and distinct tokens. Every transition completed without fallback or manual repair. Repeat requests returned the same release, and interruption tests preserved the last verified delivery.

My frozen forecast for retrieval R was 1.30 to 1.65. Actual R was 1.486, within that range. Incremental retrieval was slower on all six workloads. It missed both adoption criteria. Retrieval R exceeded my ceiling of 0.80, and the total-release ratio of 1.114 exceeded my ceiling of 0.90.

[Individual February example withheld.] Across the reserved test, all 4,180 additions and 3,674 removals were accounted for. The full unresolved inventory was empty. I found no recurring unexplained delivery change or measured manual burden that justified V3. The source leaves upstream administrative intent unknown.

## Publication review · subsequent editorial summary

I kept the original experiment privately and chose a public edition without individual record pointers. I retained the forecast, criteria, measurements and decisions. This second edition revises the presentation and reproduction instructions. The original experiment and first public edition remain separate. [Publication review](docs/PRODUCT_NOTES.md)
