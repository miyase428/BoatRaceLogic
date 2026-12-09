# Final Ubuntu bridge contract: disabled isolated preparation

Producer: miyase428/data-pipeline PR #3, pinned to
1cc077fc02433f3f6ae8569f38efeb1c7db0b49e (OPEN at review).
config/ubuntu_bridge_source.json pins every imported source file; no upstream
code or actual data is vendored into the product repository.

## Independent scopes and signed daily link

Legacy fixtures retain strict event/snapshot equality. An explicit SideEvidence
instance opts LatestDelivery into the new contract; absence is not permission
to relax the legacy rule. A signed boatrace-daily-acquisition-link/v2 uses the
dedicated boatrace-acquisition-link SSH signature namespace and exact raw bytes.
It binds attempt ID, sequence, target day, creation time, STEP7A completion hash
and event, historical-results A snapshot/table hashes/coverage, independent
history-B snapshot/hash/coverage, and current-B event/snapshot/hash/scope.
Historical A, history B and current B remain distinct; independent IDs are
never rewritten to match.

Fresh authenticated latest v2 indexes/events are still mandatory for both
streams. A later failed notice or signed failed link stops processing. Link
high-water marks persist per producer/epoch/day; an old sequence, reused
sequence with changed content, malformed scope, stale/future evidence, mixed
package, or changed signer trust is rejected. Failed link sequence is retained.
The upstream link has no producer/epoch fields; these are fixed by the explicit
signer trust and authenticated outer challenge/epoch. No invented fields are
added to the upstream signed object.

The new endpoint's latest callback carries the existing {stream, files}
payload plus an explicit side_evidence field on prediction/exhibition streams.
Prediction side_evidence is {link: {payload, signature}, historical_results,
history_package}; exhibition side_evidence is {ready: {payload, signature},
delivery: {payload, signature}}. All values holding
bytes are bounded strict Base64. Link/history objects are immutable, exact
signed bytes are preserved, history structure is validated. This callback
mapping is tested in isolation; production publication/transport routing still
requires Ubuntu agreement and deployment approval.

## Exhibition evidence

The dedicated boatrace-exhibition-ready signature binds race, event, exact B
generation, exhibition hash/snapshot, observed as-of, deadline and correction
generation. It must match the latest v2 notice and the pinned input generation.
Deadline/freshness and durable per-race correction high-water marks are checked.
The separately signed boatrace-exhibition-ready-delivery/v1 also binds the
latest notice sequence, raw notice index/event hashes and side-evidence hash;
evidence from another B generation, correction, notice or delivery is rejected.
An old calculation is rejected by input-event comparison before side-evidence
validation, so superseded work is correctly classified and never returned.
A stale/invalid signed daily link or notice is a global queue hold. A failure
inside a worker remains recorded and propagates; it cannot be hidden in a
partial result while later jobs proceed.

## Final endpoint and acknowledgements

The isolated AF_UNIX peer runs Ubuntu IsolatedBridgeEndpoint.handle unchanged,
with real NoticeProducer/readiness/acquisition functions and the real
PredictionResultReceiver, disposable artificial signing keys and a private
same-UID socket. Operational SSH transport remains disabled.

The final endpoint returns {status, sha256, object_verified}. The authenticated
challenge binds the response to the full request and result hash; the full
result hash also binds sequence, B/exhibition generations, model bundle and
formal_eligible=false. Legacy enriched ACKs retain field-for-field checks.
Unknown ACK leaves persistent pending state. Receipt reconciliation verifies
the stored full object hash; not_found cannot clear uncertainty or trigger a
blind resend. A complete duplicate is idempotent.

## Approval and model boundaries

Registration approval fixtures use compatibility/v2 with explicit
official-effective policy and model/configuration/verification evidence hashes.
A separately hashed provenance-reconciliation object binds the artificial
archive and current manifest to four artificial source-evidence files; changing
any source is rejected. No real approval or racer-period data is included.
A registration approval never authorizes a formal model switch.
2604 remains the December 2026 official term; 2610 is January-June 2027.
Twelve venue model training-term lineage remains UNKNOWN, comparison only.
3C wall/4C attack remain BLOCKED without canonical ledger originals.

No production connection, real analysis DB write, historical sync, formal
prediction save, auth/service/OS change, or automatic operation is authorized
by this implementation. Actual sync receipts and existing 7A permits/locks/
holds remain independent prerequisites. Fixture success is not sync success.

## Activation checklist

Separately approve final Ubuntu source deployment and callback mapping;
persistent path/ownership, signing trust/rotation/revocation; read/ingest
identities and minimum SELECT grants; actual snapshot/notice/return transport;
existing 7A writer release/policy or single-use approval, fresh backup and
post-commit audit; then a limited real end-to-end trial. Formal model/Web/PWA
use and auto start each require their own approval. Keep passphrase protection.
