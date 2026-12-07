# STEP 7-D / 7-E isolated prediction-flow foundation

## Boundary and readiness

This is a preparation implementation. The orchestrator and worker explicitly
reject the real `analysis-readonly` database mode. They can only use an owned,
Unix-only disposable `prerace_fixture` PostgreSQL instance. Nothing installs a
service, starts a production tunnel, requests new source SELECT grants, applies
data to the real analysis database, writes formal/Strict Forward outputs, or
returns data to the real Ubuntu/Web/PWA environment.

Independent implemented paths have passing artificial-fixture tests. Production
readiness is **PARTIAL/BLOCKED**, not implied by an end-to-end preparation pass.
STEP 7-F owns any later display integration and formal-use authorization.

## Morning orchestration

`python3 -B -m analysis.prediction_flow.cli --preparation-only` is the common
entry for Codex, WSL, a future Windows wrapper and status inspection. It requires
a private 0600 `boatrace-prediction-flow-fixture/v1` plan for execution, and has no
apply flag. The plan references only external private fixture data/configs;
no real data, credentials or venv are committed. `--fixture-now` is an explicit
fixture-only reproducibility clock, not an operational clock override.

Stages are:

1. Obtain and verify BOTH latest historical-results and prediction-input states.
2. Audit historical A tables with the unchanged STEP 7-A `classify` contract.
3. Accept/reconcile explicitly supplied history-B generations; never overwrite.
4. Accept the immutable current B/term generation and pin its SHA256.
5. Select an explicit official-effective or legacy-replay term mode, keeping
   training-policy certification false unless proven elsewhere.
6. Prepare derived-fact candidates using the existing READ ONLY/in-memory path.
7. Run venue batches of primary/base/course-statistics and twelve-venue ML.
8. Validate and atomically return versioned comparison envelopes to mock Ubuntu.

The historical bridge currently performs a **READ ONLY audit**, not a new A-table
writer. Missing insert candidates, changed/destination-only, zero-master or
unconfirmed source coverage stop prediction. `dry_run_pass` is never renamed
`sync_success`. Actual synchronization must later delegate to the existing
approval/policy-limited STEP 7-A entry, with its dates, budgets, one-shot versus
continuing authority, transaction, writer locks and unknown-COMMIT rules intact.
That operational delegation is not enabled in this preparation release.

History-B additions remain accepted immutable overlays. The caller supplies the
accepted generation IDs; workers verify them and use them with the same local
snapshot. No real B-table INSERT/UPDATE/DELETE is implemented here.

## Notification compatibility and freshness

The existing signed v2 latest index / event format is reused unchanged. Historical
and B-input streams must bind the expected dates, acquisition event ID and source
snapshot. The historical audit also binds the actual signed source package hash.
Latest failed attempts are durably observed; another stream's success cannot hide
a failure. Every public run, resumed job and result publication rechecks the
latest state. Missing upstream/latest access holds; cached success is insufficient.

The fixture provider is deliberately named `FixtureLatest`. `FileFixtureLatest`
reloads the signed files on every refresh, preserving exact signed bytes (pretty
JSON and the existing legacy historical signature format are not canonicalized
before verification). These providers are NOT an implemented production delivery
protocol. Ubuntu must confirm acquisition-ID pairing, durable latest/failed-state
publication, signature key/identity/epoch and authenticated retrieval. No new
incompatible wire state or real completion notification is fabricated.

Exhibition uses a separate routed stream of the same existing
`prediction_inputs_ready` state. It binds its own package/event/source-snapshot
and references the accepted B-generation hash. It does not require re-exporting
historical results under every exhibition event. The historical/B readiness pair
is still independently verified. This routing remains an Ubuntu acceptance item.

A fresh B generation is required before late-race use. The morning capture is not
silently reused all afternoon: B and exhibition as-of ages, latest event identity,
changes/cancellations and deadline are rechecked. A superseding input event holds
old work. After-deadline data requires explicit `postdeadline_reference`; all
preparation results, including before-deadline ones, remain non-formal.

## Task identity, concurrency and restart

All workers import one exported REPEATABLE READ READ ONLY PostgreSQL snapshot,
held open by the controller. Mutable current result/payout rows remain fenced;
post-exhibition B/racer/exhibition views come from accepted immutable inputs.
The exported-snapshot extension is fixture-only and defaults off in the existing
local DB API, preserving the prior real-readonly behavior.

The task key binds B/exhibition generations, full local historical input hash,
term mode, calculation/feature/model manifest dependencies and explicit race list.
A checked dependency manifest pins the calculation recipe; model bytes/manifests
still undergo existing frozen SHA checks. The transient exported snapshot handle
is not the durable task identity, so restart with equal input hashes does not
repeat completed prediction work. Saved result hashes and input/recipe fields
are rechecked before reuse. Corrupt/missing results hold instead of pretending
that a completed receipt is sufficient.

A nonblocking process flock prevents concurrent orchestrators. Venue tasks run
with at most two fresh workers; BLAS/OpenMP threads are one. Per-worker address
space is limited to 2 GiB, CPU time to 60 seconds and wall time to 90 seconds;
actual RSS is monitored against the allocated worker budget (default total
768 MiB for two workers, excluding controller/PostgreSQL). Timeout/memory failure
terminates only the process group created by this runner, including its PHP child.
The service draft is not a cgroup-enforced whole-WSL memory guarantee.

Jobs, attempts, private caches and result receipts are durable. Known per-race
input holds are recorded and returned as non-formal held results; other races
continue. A common model/artifact failure holds its venue task. Missing receipts
for an interrupted job, generation or COMMIT marker require operator review.
There is no infinite automatic retry. Existing successful results are retained.

## Exhibition contract and post-exhibition coverage

`boatrace-exhibition-input/v1` is separate from A/B storage. It binds B-generation,
race code, lane/player identity, actual entry course, measurements, observed/
captured/as-of/deadline times, publication/missing metadata and optional independently
observed venue average. Active lanes and unique courses must match B cancellations.
Corrections append a new generation. NULL remains NULL, including unpublished
straight times; the adapter never converts absent measurements to zero.

Post-exhibition views expose only the pinned race's exhibition, frozen B/racer
rows and past history. Current results/payouts are unavailable even after deadline.
The test path does not depend on mutable physical current exhibition rows.

| Component | Implemented preparation coverage |
|---|---|
| AI 1st rate v5 | Unchanged real model, frozen-view inference |
| General tenkai v1 | Unchanged real model, frozen-view inference |
| Course-sign ML | Unchanged twelve-venue model path with pinned exhibition |
| Secondary evaluation | Existing course-ML secondary feature scoring only |
| SUM | Existing selected-feature sum intervals only |
| Slit | Existing C_ST_RANK/pattern calculation over pinned views |
| Formal Web second/final | BLOCKED: complete verified input graph/parity absent |
| AI 2nd/3rd | Standalone real-model synthetic-vector smoke PASS; flow integration BLOCKED pending verified final-prediction features |
| Full corrected SUM probability chain | NOT_TESTED in this flow |
| 3C-wall / 4C-attack live AI | BLOCKED: separate as-of/activation/readiness contracts not accepted |

The independent AI2nd/3rd smoke uses fully specified artificial first/final feature
vectors, checks six boats and all 120 combinations and verifies 100% probability
totals. It does not manufacture final features inside the operational input graph.

Generic tenkai v1 is NOT represented as proof of the distinct 3C-wall/4C-attack
live pipelines. Those formal/live entrypoints and their activation ledgers are
not executed. Secondary/SUM partial coverage is labelled explicitly in returned
component status. Missing required measurements hold the affected auxiliary
component; inputs are preserved rather than altered to force inference.

## Return contract and mock Ubuntu

`boatrace-prediction-return/v1` includes race, prediction kind/phase, B and
exhibition generations, historical input hash, calculation recipe hash, combined
input hash, event/sequence, model versions/hashes, term policy, execution/as-of/
deadline, result, formal-use flag and hold reasons. Finite float results are
encoded as decimal strings; NULL is unchanged. The receiver recomputes cross-field
input binding and validates encoding, hashes and required metadata.

Every return is `formal_eligible=false`. Existing weights are not certified for
a new term policy merely because fixture output matches. The mock receiver uses
create-only attempts, fsynced staging, atomic final-directory rename and a receipt.
Exact duplicates are idempotent; same-sequence conflicting or older results are
rejected. Corrections retain prior generations. A final-rename/ack loss remains
pending until the operator verifies the exact final and attempt hash; automatic
adoption/retry is forbidden. A stage-only failure remains held, not published.
There is no real SCP/Ubuntu return adapter or Web/PWA write in this change.

## Term handoff and model lineage findings

The local handoff archive matches requested SHA256
`bb8b62f65cfe5314622f088dc1f23cc38ad7777817a6de47be51b83b9ff51aa6`.
Private evidence records its path; no data from it is copied into Git or activated.
2604 has 1,643 rows, 2610 has 1,658 rows. The 144-column schema, PKs, provenance
validator, package/file SHA lists and typed CSV/JSON full-row equality passed.
CSV comparison uses the upstream parser's strip/integer/Decimal/date rules,
not raw string equality of padded integer/numeric representations.

2604 applies July-December 2026; 2610 applies January-June 2027. Actual acquisition
is 2026-12-04, preserved separately from May/November publication. Archive hashes
do not attest publisher identity. No installed LZH decoder was available, so
fresh decompression/member CRC validation is NOT_TESTED; no package was installed.
The received raw LZH bytes and producer-converted data hashes were verified.

Twelve frozen fitted model dictionaries and 123 target feature schemas were
inspected. None of the twelve manifests supplied an explicit certified training
term-policy ID. The checked-in training source reaches the legacy term selector,
but that current source is not proof of the source commit/period inputs used for
each fitted artifact. Old replay and official-effective candidates remain separate;
no real handoff rows were fed to formal prediction or written to the real DB.

## Test and operation handoff

New contract tests cover latest failed versus another ready stream, stale/replayed
notices, missing latest transport, scope/event/hash mismatch, COMMIT/generation/
job pending, model bytes/recipe mismatch, transfer interruption, duplicate/restart,
NULL and deadline/reference rules. The existing affected input contracts and
12-venue legacy parity tests are reused; unrelated accepted large suites are not
repeated. Disposable-PG integration covers an artificial full 24-venue/288-race
day, morning return, same-event restart, unavailable latest state, exhibition
acceptance and post-exhibition return. Each run cleans up only its own cluster.

Examples under `ops/prediction_flow/` are drafts, not registered tasks/services.
Windows/WSL reboot and real SSH-agent recovery are operational NOT_TESTED scenarios
here; ledger re-creation and failure states are simulated. Keep passphrases; any
unattended auth change needs separate approval. An offline PC needs retained,
authenticated latest events on Ubuntu, not guessed readiness based on time.

Before STEP 7-F or real operation: receive Ubuntu recovery/deployment completion,
confirm producer exports and latest/exhibition routing, explicitly approve source
SELECT scopes and return namespace, implement/review the real delivery/apply
adapters, certify model training-period lineage, fill the blocked post-prediction
input graphs, validate approved real fixtures, and obtain separate activation
approval. No schedule, credential or production privilege is changed by this PR.
