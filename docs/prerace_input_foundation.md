# STEP 7-B / 7-C: local prediction-input preparation

This is a preparation release. It does not authorize production SELECT grants,
real analysis-table writes, model activation, historical backfill, scheduled jobs,
or a change to the existing historical-results INSERT-only policy.

## Separate data contracts

`analysis/prerace/snapshot_contract.py` defines `boatrace-prerace-input/v1`.
A producer must export the complete race catalog and B-table sets for its
explicitly approved scope in one source snapshot. `race_entry` (8 columns),
`player_stats` (8), `engine_specs` (7), and `racer_results` (144) use the reviewed
PostgreSQL column types. Numeric values are lossless decimal strings; NULL is
preserved. No extra columns, primary-key duplicates, orphan B rows, conflicting
boat assignments, race-code/date mismatches, or guessed metadata are accepted.

Current inputs are immutable file generations, NOT rows inserted into the
historical three result tables. The catalog contains venue, stadium name, race
number, race date, deadline, scheduled/withdrawn lanes, cancellation, publication,
fetch time, and source reference. Active boats must exist. Cancelled races and
withdrawn boats remain represented; the existing six-boat models are held when
ineligible rather than silently dropping the input record.

`history_b` is a separate, explicitly bounded, past-date supplement. The normal
analysis database is not modified. Accepted history generations can be overlaid
on one local READ ONLY snapshot. Local date AND race-code range checks include
ambiguous rows so that date mismatches and orphan rows stop processing. Before
use, the whole local B range is compared again. Same-key changes and
destination-only rows stop processing; late new rows are visible without changing
existing tables. Overlapping generations with different contents also stop.
The scope is at most 31 days, 20,000 rows/table and 16 MiB/input JSON; split larger
catch-up work into separately approved smaller scopes. No automatic backfill.

## Generation acceptance and recovery

`python3 -B -m analysis.prerace.receive --help` is the offline acceptance entry.
It requires a package, original evidence assets, explicit scope/row budget,
trusted signer file/hash, latest signed index, signed event, and, for history B,
a local baseline. `export_baseline` produces the bounded baseline with a
separate READ ONLY identity/hash provenance record. Output files are create-only.
Fixture notices are rejected by the operational receiver; fixture acceptance is
available only through the test harness. There is no production fetcher or
additional production SELECT probe in this change.

The store must be a new, private directory outside the repository, old runtime,
release and backup trees. Acceptance takes a nonblocking flock, validates all
rows and evidence, writes an fsynced attempt, stages and verifies files, and
atomically renames a complete generation before writing its receipt. Old
versions are retained. Exact repeated events are idempotent; event reuse with
changed contents is rejected. Readers pin a specific verified generation hash;
no moving `latest` pointer can change an in-flight prediction input.

Any attempt without a receipt/resolution blocks new use. Stage failure and
rename-before-receipt failure require an explicit operator reconciliation using
the exact attempt hash. No auto retry, auto deletion, or automatic adoption of
an uncertain final generation is implemented. Read-only file generations do not
have a DB COMMIT; the historical-results COMMIT uncertainty contract is unchanged.

## Producer notifications

`historical_results_ready` and `prediction_inputs_ready` are distinct signed
states, with separate scope/package/source-snapshot binding. The signed v2 latest
index binds producer, epoch, monotonic sequence, event ID/hash, scope, source
snapshot, package hash, issuance and expiry. The event is separately signed in
OpenSSH namespace `boatrace-acquisition-state`. Failed latest attempts are
persisted in the private notice journal before stopping; a previously observed
older success cannot undo them. Signature mismatch, wrong target, stale event,
sequence reuse, and replay are rejected. Old signed
`dashboard-acquisition-completion/v1` historical events remain verify-compatible
under their original namespace; STEP 7-A's implementation is unchanged.

A signature proves possession of an approved signer, not that an incomplete
producer export is complete. Ubuntu still needs an agreed schema/catalog
completeness proof, protected signing-key setup, and durable authenticated latest
index transport. A local journal cannot detect a newer upstream failure that has
never been delivered; a fresh signed latest response/anti-replay delivery
protocol is required before unattended operation. No real completion notice is
fabricated by these tests. Signing keys in tests are disposable fixture keys.

## Local-only prediction adapters

`analysis/prerace/launch.py` selects a private, pinned venv and executes a fresh
comparison-only worker. `predict.py` requires `--comparison-only`, an explicit
local DB configuration, accepted generation, evidence assets and explicit term
mode. It emits no formal prediction file, ledger or Strict Forward output.

The database configuration has exactly: `format`, `mode`, `socket_dir`, `port`,
`database`, `user`, `data_directory`, `state_roots`, `legacy_root`,
`max_snapshot_age_seconds`. For `analysis-readonly`, the only socket is
`/run/postgresql`, port 5432, database `boatrace_analysis`; the connected database,
current_user, Unix transport, PostgreSQL 17, REPEATABLE READ and READ ONLY are
checked. The caller must name the expected local user explicitly. PG environment
variables/services/password-file fallback are ignored. All configured and
existing release runtime/state guards plus the old runtime guard are checked;
missing guard directories stop processing. No source DB or HTTP fallback exists.
A fixture mode additionally verifies its private `/tmp/prerace-integration-HEX`
cluster data directory, distinct port and fixture database. It cannot select the
real database.

Real input use requires a current-day generation, bounded freshness (1..3600
seconds explicitly configured) and a not-yet-passed deadline. The immutable
input capture/as-of time and the local historical database snapshot observation
time are recorded separately. Current state tables without update timestamps
cannot reconstruct historical knowledge as of a past timestamp; no historical
as-of completeness claim is made from these tables.

Primary score calculation was extracted verbatim from `public/calc_scores.php`
to `common/primary_score_calculator.php`. The Web HTTP fetch/response contract
and every scoring expression are preserved. The local entry uses frozen rows
instead of the production HTTP endpoint. The existing `BaseWinRateLogic` class
is unchanged: only its three audited SQL result sets are supplied by a frozen
PDO adapter. Its calculations and output were compared with the original class
on the same isolated data. Course statistics use the same prior winner counts.

The twelve unchanged venue-model artifacts/manifests are SHA256 checked before
loading. Historical SQL and all psycopg2 connects are bound to one verified local
READ ONLY owner; TCP sockets are denied in that worker. Day fences exclude all
current/future result, payout and exhibition rows; the target entries and racer
rows come only from the pinned generation. `--base` alone was shown to retain a
current-exhibition join in the original target SQL. The new adapter removes that
I/O dependency, without changing feature arithmetic or fitted weights.

## Period provenance and model compatibility

December 2026 official-effective input is **2604**; January 2027 is **2610**.
The existing PR #8 contract separates official-effective, published-latest
research and explicit legacy replay. The legacy route may request 2610 in
December; it is confined here to offline comparison. Missing 2610 alone does not
hold an official-effective December comparison. Unknown training term policy
still makes every output ineligible for formal prediction. Matching runtime and
fixture output does not certify a model under a changed term policy.

User-reported upstream originals (not locally received or independently verified
in this task):

| File | Rows | SHA256 | Review | Effective | Published |
|---|---:|---|---|---|---|
| fan2604.lzh | 1,643 | 5c1e21cfe5a4dd53ea26eb07aca4905c4c20c3160b4a206ba96e92702eb4b46d | 2025-11-01..2026-04-30 | 2026-07-01..12-31 | 2026-05-18 |
| fan2610.lzh | 1,658 | 14588e0a1e84da944fe532ba0df438eb39e0d2b069b467484d6626bd68b56174 | 2026-05-01..10-31 | 2027-01-01..06-30 | 2026-11-23 |

Upstream interface review: https://github.com/miyase428/data-pipeline/pull/1
at reviewed head `3ab5667a0b0f07f6667688854424abcc5dd86f3e`.
The upstream proposal preserves future 2610 without activating it in December.
Its 141-column equality report and three-column 2604 repair remain Ubuntu-side
claims until the delivered original/CSV/manifests are received and compared.
An archive SHA alone does not prove publisher authenticity. A new retrieval time
must never replace an unknown historical retrieval time. Raw 1970 calculation
dates may be retained as raw DB values, never promoted to valid review provenance.

## Dedicated environments and derived facts

Six venue models use scikit-learn 1.4.1.post1 / NumPy 1.26.4; the other six and
post-exhibition fixture workers use scikit-learn 1.9.1 / NumPy 2.2.6. Requirements
are pinned separately. The NumPy 2 pickle format failed under NumPy 1.26; no
model bytes or pickle shims were changed. Python 3.12 dedicated venvs isolate the
runtime. The wheel-bundled libgomp is referenced only through a private per-venv
symlink and child LD_LIBRARY_PATH; no OS package or system Python was changed.
Runtime settings are private 0600 external files and are not committed.

`derived_history.prepare_facts` runs the original race-fact SELECT expression
and the original SUM rolling-183-day calculation through a READ ONLY owner and
in-memory sink. Existing DELETE/INSERT/ANALYZE requests from the reused SUM
routine never reach PostgreSQL. New results are immutable candidate data;
existing facts are not refreshed. The harness materializes only separate tables
inside the disposable fixture cluster. Real table migration/activation needs a
new snapshot, backup, approval and isolated new generation; never run the old
rebuild main against the analysis database.

## Tests and release boundary

Run the new unit suite with Python's unittest. Run the PostgreSQL harness only
with the dedicated modern venv and explicit private runtime settings; it creates
its own cluster, disables TCP, loads only artificial data and removes that
cluster in finally. `--only` limits reruns to changed checks. It does not run
formal prediction, contact production, alter services or install packages.

An independent release must retain this document, selected source/dependencies,
fixed model bytes/manifests and requirements, plus a file hash/permission manifest
and an explicit hold marker. Do not include snapshots, artificial signing keys,
venvs, credentials, runtime state, receipts or existing evidence in Git/release
source. No active release pointer, Web route, service or timer is switched.

## STEP 7-D / 7-E handoff and remaining approvals

- Receive Ubuntu's complete snapshot/B-history schema export contract and signed
  latest-attempt delivery design; additional production SELECT is still unapproved.
- Receive authentic originals/144-column exports and actual acquisition metadata;
  compare locally without applying the three-column repair to the real DB.
- Establish a signed scope policy and generation store; obtain explicit approval
  before any real analysis-table writer or data migration is introduced.
- Confirm model training-period lineage and evaluate official-effective inputs
  on approved real fixtures before enabling any formal prediction.
- Configure unattended auth only after separate approval; retain passphrases.
- Preserve past-result INSERT-only, approval manifests, changed/destination-only
  stops, unknown-COMMIT holds, old/new writer exclusion and date restrictions.
- Retain STEP 7-A's maximum 31-day renewable operation policy. Ready notifications
  must be genuine, not a fixed-time assumption; delayed/missing Windows delivery
  requires durable upstream retention and replay protection.
- Keep exhibition_live daytime synchronization and real exhibition-after/tenkai
  activation in STEP 7-E. Their present inference tests use artificial fixtures.
