# STEP 7-F2-B: disabled Ubuntu / WSL bridge preparation

## Pinned contracts and result

BoatRaceLogic base: fea29b4de7a306aa38b5cd541d79f5a011a42197.
Ubuntu producer/receiver: data-pipeline PR #3 HEAD
35ac3da5282b4accfe23d62defb24e6ed8f31a21, OPEN and not production deployed.
The cross-repository test verifies every downloaded source SHA256 against
config/ubuntu_bridge_source.json. Upstream code is kept outside Git and is not
modified, vendored or deployed by this change.

| Item | Compatibility / hold |
|---|---|
| B / racer / observed catalog | Same full schema and immutable input/v1; one upstream READ ONLY export generation |
| Signed latest index/event | Exact v2 signed bytes, namespace, expiry, epoch, sequence and package hash preserved |
| Exhibition | Existing input/v1, fixed B generation and race identity; NULL remains NULL |
| Prediction return | Existing return/v1; actual PR3 PredictionResultReceiver accepts isolated consumer outputs |
| Historical ready | PR3 derives source_snapshot_id from STEP7-A completion hash |
| Current B ready | PR3 derives a different source_snapshot_id from B content |
| Existing fixture orchestrator pair | Requires the SAME acquisition event and snapshot ID; real derived A/B IDs therefore HOLD |
| Exhibition ready CLI | PR3 has export but no derived ready publisher; generic publish command permits failed only |
| Registration approval | Separate signed REGISTER_OFFICIAL_TERM approval; formal_prediction_switch_authorized must stay false |

The A/B linkage and exhibition-ready publisher need Ubuntu/WSL contract agreement.
The legacy pair check is NOT relaxed. The real executor continues to reject
non-fixture notices and real DB configuration. A library-level artificial common
acquisition identity is used only in the isolated performance run; this is not
evidence that the operational producer CLI is connected.

## Notification delivery proposal

The outer boatrace-bridge-transport-proposal/v1 envelope is a PROPOSAL awaiting
Ubuntu approval, not a new producer contract silently declared deployed.
It wraps unchanged signed notification/package bytes and unchanged return/v1.
Its signing namespace is boatrace-bridge-transport; existing acquisition and
registration namespaces are not reused.

ChallengeChannel sends a random request ID and nonce. A reply signature binds
that nonce, request hash, operation, stream/race selector, producer, epoch,
issue/expiry times and payload hash. The maximum reply age is 30 seconds.
Frames are length bounded (32 MiB); package components are bounded to 16 MiB.
Duplicate JSON keys, raw floating numbers, nonfinite JSON, bad Base64, unexpected
fields, wrong scope/epoch/nonce, stale response and untrusted signatures stop.

The only implemented byte transport is AF_UNIX under private /tmp/bridge-fixture-*
with directory 0700, socket 0600, same-UID SO_PEERCRED and timeouts. It cannot
connect to TCP, production SSH, PostgreSQL or an arbitrary local socket.
DisabledSSHTransport always refuses a real connection; changing enabled=true
does not activate it. No production endpoint/key/credential defaults exist.

LatestDelivery preserves the exact signed index/event bytes (including newline),
uses existing NoticeJournal validation, and checks semantic package digest.
Historical, B and exhibition high-water marks are independent. Exhibition selectors
bind race_code outside the existing signed index without changing its schema.
A persistent external journal_root must remain stable across jobs, generations,
Windows/WSL restarts and retries. It is never replaced by a transient job folder.
The fixture peer takes the existing producer lock in shared mode for at most one second before reading a coherent signed tuple; a crash-pending producer remains a hold. A failed latest attempt is retained and blocks old success; unavailable producer
state is not replaced with a cache. Package cache clears on any refresh failure.

Before outbound communication, the client writes a durable attempt. Unknown
response leaves a hold and never loops/retries. Latest-only holds may be resolved
explicitly by a fresh authenticated read. Return holds require a new challenged,
signed receipt query proving the exact object still exists; not-found is NOT
permission to retransmit. Known source failure remains a failure after recovery.

## Historical delegation and B overlay

historical_plan reuses existing STEP7-A plan/classify and emits the existing
dashboard_execution.py --permit command as a DISABLED plan. It does not execute
a product CLI or issue its own permit. Source-only insertion, past-date scope,
at most 7 days and 20,000 rows/day are checked; changed/destination_only,
ambiguous race_date, missing parent, duplicate PK or an unconfirmed empty day stop.
The actual existing entry must still validate policy/manifest, a single RR/READ
ONLY source snapshot, full schema/columns/hash, all six locks, INSERT-only target
transaction, pre/post-COMMIT audit, product/execution receipts and persistent holds.
Dry-run cannot authorize prediction. Pure receipt consistency checking here does
not grant operational authority and keeps analysis_ready=false.

history_overlay_plan uses the existing immutable history_b validator/diff.
For the known November 28 baseline, an initial proposal is November 29–December 5,
then December 6–7 (as of December 8). Audit actual destination first; each package
is at most 7 past days, 20,000 rows/table and 16 MiB. Do not assume these rows are
already present or silently backfill before November 29. Changed/destination-only
or orphan ambiguity stops; accepted overlays create new immutable generations.

## Result delivery and queue

ReturnDelivery stages the full validated return/v1 privately, receives only
hash/sequence/B/EX/model-bound acknowledgement, and maintains formal_eligible=false.
Actual PR3 receiver validates/stages/atomically finalizes the object. Exact
duplicates are idempotent; older sequence/as-of and conflicting same sequence
stop. ACK loss leaves persistent sender and channel holds. Receipt reconciliation
does not retransmit the payload. Only verified acknowledged packets can be read
back by the existing orchestrator's resume checks.

The fixture receiver serializes the upstream observation-order check and store
operation; no other writer may bypass that wrapper in its namespace. A production
transport must enforce the same sole-writer rule and test crash/fsync recovery
before approval. Signed receipt responses verify the stored full object hash,
not just a receiver log line.

ExhibitionQueue is fixture-only with at most two global race jobs. Existing
orchestrators each use one worker so total model-worker parallelism stays two.
Immutable tickets pin B/EX, all model manifests plus calculation recipe, and as-of/deadline. New generations
supersede older work before publication; expired jobs do not publish. Completed
jobs are skipped on restart. Unknown interrupted work is held, not automatically
retried. Authentication/latest/commit uncertainty creates a global persistent
hold and stops further submissions. Individual known failures remain isolated.
No model activation, service or scheduler is added.

## Remaining approvals

1. Merge/deploy Ubuntu PR3 separately and agree on A/B acquisition linkage.
2. Add reviewed exhibition-ready derivation and race-scoped latest routing.
3. Approve the outer transport/nonce/receipt protocol, persistent ownership,
   signing trust/rotation/revocation, byte transport and namespace.
4. Current DB tunnel SSH user is restricted to PostgreSQL forwarding: do not
   assume remote command, SCP/SFTP or result-return permission. No reuse or grant
   is attempted here.
5. Approve source SELECT for B/racer/exhibition/catalog and explicit READ ONLY
   expected DB/user; optional upstream expected-user must be made explicit.
6. Approve continuous policy or exact single-run manifest for any real INSERT;
   retain all existing guards and post-audit requirements.
7. Accept real deployment/config/model/canonical evidence and formal-use gates.
8. Scheduling, unattended authentication and Web/PWA are separate approvals.

All real connection, actual analysis DB write, formal prediction, Strict Forward,
model training/activation, service configuration and automatic delivery remain OFF.
