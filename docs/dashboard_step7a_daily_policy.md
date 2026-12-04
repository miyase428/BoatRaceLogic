# STEP 7-A: bounded daily synchronization and historical reconciliation

## Operational entry and authority

`dashboard_daily_policy.py --policy PATH --completion PATH --signature PATH --dry-run|--apply`
requires a separately user-approved external0600 `dashboard-continuous-policy/v1` policy.
The checked-in proposal has a different format, invalid IDs/times/hashes and is NOT executable.
No real continuous policy, signing trust file, scheduler or automatic activation is provisioned here.
Single-use manual authorization remains distinct. The daily manager derives only scoped single-use
permits after validating policy and signed completion; children bind both authority files plus the
active parent attempt/PID/start time. Revocation, mutation or expiration stops the child at checkpoints.
The policy is an operator approval artifact, not proof against arbitrary same-UID edits/SQL.

Scope binds commit/tree/product manifest/config, DB/user/Unix/source/SSH identities, legacy entry
hashes and all previous operational runtime roots. Max validity31days. Limits: audit30days, bounded
catchup, scanned days, insert days, rows/day/run, source throttle, and acquisition freshness.
Default insertion lower bound is2026-11-28 in the proposal; older history is audit-only and a detected
addition outside insert scope stops for review. Never silently extend the date window or backfill.

## State and data

All planned dates are re-read on source and target, never trusted solely from success logs or max DB
date. A verified historical bootstrap receipt defines the initial gap cursor. Only actual per-day
commits or full source/target equality during an approved insert-mode run advance reconciliation;
audit/dry-run receipts do not become sync success. Equality evidence/real product receipts are
revalidated before accepting historical day records. Master0 is empty_unconfirmed, not permanently
done. Gaps exceeding the approved cap stop with a manual-backfill requirement. Recent30days are
re-audited even after success, preserving partial/zero-detail races. Older-than-window corrections
remain a monthly/history-audit requirement; no update timestamp means complete historical tracking
cannot be claimed. UPDATE/DELETE are not implemented.

A durable policy attempt precedes child work; failed/unresolved policy attempts block new daily AND
manual entries, including across prior runtime generations. The active locked parent is the only
exception for its own child permits. New/old runtimes share legacy daily->range->single exclusion;
new registered locks are held for current and guarded prior roots, with inode and file checks until
all owned descendants are reaped. Old non-locking one-off/PG-test paths must not be manually run.
No previous audit/state is copied or erased to make a new runtime appear clear. Parent SIGKILL and
unknown COMMIT retain durable barriers. Recovery is investigation/explicit resolution, not retry.

Per-run audit/insert event receipts are separate; duplicate signed completion IDs do no DB work.
Same ID with different content is rejected. Source or target mutation after policy audit is caught
by the existing fresh-read/snapshot-hash apply preflight. Three tables commit atomically per day;
a later failure does not undo already committed earlier days. Full pre/postcommit comparison and
product/execution receipts remain authoritative. All run budgets are checked before first apply.
A successful policy can signal analysis_ready only for insert-mode fully reconciled nonempty days;
audit, duplicate, empty-unconfirmed, acquisition failure, conflict/auth/commit uncertainty do not.
No downstream analysis launcher is installed by this work.

## Completion attestation and Pi08:15 integration proposal

Pi fetch success alone is insufficient: the acquisition run must have also committed and verified
all three tables on Ubuntu. Publish atomic signed `dashboard-acquisition-completion/v1` metadata
with run/event ID, producer/host/DB, JST run day, finished epoch, completed-through (yesterday), exit0
and success for all three dependencies. Sign only after final Ubuntu ingestion; sign failed events
on acquisition/import failure. The reason for BWK2026-12-02 cancellation remains UNKNOWN and rows
are preserved. Detached OpenSSH signatures use namespace dashboard-acquisition and a separately
approved public allowed_signers file pinned by policy hash. No private signing key is copied to WSL.
Notification transport must return the latest ATTEMPT (including failures), not select an old success.
Events/signatures and a latest index must persist across Windows downtime with bounded retention.

Current boatrace_sync_ssh is forwarding-only/maxsessions0: it cannot read a completion file via a
remote command/SFTP. Do not pretend the existing DB tunnel carries job completion, and do not widen
that account. Options for later approval: a separate narrowly forced-command read-only completion
endpoint; an existing approved Windows SSH read path; or a separate completion table/SELECT grant.
The table option is outside today's three-table rights. A source-signed current index/challenge
reply is preferable for strict freshness; a recently signed stale-success file cannot by itself prove
there was no newer failed attempt. This trust/transport setup remains NOT_CONFIGURED.

Recommended future wake path: Windows login/periodic wake starts WSL and polls the durable latest
completion. Timers wake/check only; signed normal completion triggers synchronization. No fixed
08:xx time is used as evidence of success. On Pi failure, no synchronization/analysis. Ubuntu->Windows
push/WSL SSH is optional and requires reachability/sshd review; WSL sshd is not enabled here.
No Pi/Ubuntu scripts, cron, systemd or Windows tasks are changed in STEP7-A.

## Restart/authentication recovery

Windows/WSL shutdown loses the current WSL agent unlock. Default behavior is noninteractive safe
stop, no passphrase prompt and no repeated retry. User may later unlock through the previously
reviewed unlock_dashboard_agent.sh in a single terminal, then explicitly retry with new approval
only after checking all pending state. Existing passphrases are never removed or stored in plaintext.
Options for future approval: manual unlock per WSL boot (current safest/no changes); Windows agent
bridge (tool/access review, persistent Windows trust); separate restricted automation key protected by
Linux0600/home0700 and verified disk encryption (new credential/registration approval required);
hardware-backed signing/agent where compatible. None is selected or provisioned here.

If local PostgreSQL is stopped, stop and report; do not switch to production or restart services.
Network/SSH/PG/parent failure preserves attempts; unknown COMMIT requires actual DB/receipt review.
Long PC downtime produces bounded missing-date detection, not unlimited backfill. Backup/receipt
preservation and old-code rollback cannot bypass new barriers. Later automatic operation needs
explicit policy/time/row limits, completion signing+transport, authentication choice, recovery/runbook,
and separate scheduler approval. Normal WSL analysis continues to use local analysis DB only.

## Verification scope

Unit tests use artificial private fixtures; signing keys are ephemeral test-only, not SSH credentials.
The full product CLI test uses new Unix-only PostgreSQL instances and a LOCAL fixture SSH proxy,
including actual server COMMIT response loss through the permit entry and zero-connection retry
rejection. No live database is used for faults. Live checks are read-only with manual single-day
permits, never a real continuous policy. STEP7-B must finish trusted completion transport/auth and
operational enablement approvals; ML/exhibition/prediction logic is unchanged.
