# Release admission and legacy-state safety

Default execution remains denied. The single-day permit supervisor described in
`dashboard_execution_permits.md` is the only authorized path. Python daily/range/aggregation
remain closed; no global activation flag, scheduler or state migration is added.

## Analysis identity

All three product PDO entrypoints use `dashboardAssertAnalysisIdentity` after BEGIN and
before table reads/inserts: exact database and current_user from external settings, Unix
socket path, inet_server_addr IS NULL, and expected transaction_read_only. Apply verifies
again before precommit comparison and after COMMIT in its read-only verification transaction.
There is no source fallback. Aggregation formulas, JOINs, Wilson and output schema are unchanged.
Source retains the dedicated SELECT role identity and REPEATABLE READ READ ONLY checks.

## State is not portable by copying

Legacy commit-verified/log/dry_run_pass records are historical evidence, never new verified
receipts. Preserve original audits and hashes; no automatic imports, repairs or flag copying.
Both generations' unresolved attempts, commit-pending, incomplete records or corrupt receipts
block cutover. Unknown COMMIT must be reconciled against the actual DB before any retry.
Code rollback must retain new attempts/receipts/locks and cannot resume old writers that ignore them.
DB rollback is a separate approved recovery task; never undo INSERTs with automatic DELETE.

`dashboard_transition_check.py` observes both state areas and existing locks read-only,
without creating/deleting lock files or registering lock inodes. It fails on held/replaced/
unregistered locks and unresolved records. It never returns safe_to_activate=true.
A successful observation is not a race-free fence and never grants execution authority.
New runtime begins empty, not automatically certified clean; an independent transition
review must reconcile all legacy/new evidence and actual DB state immediately before activation.

## Writer exclusion and rollback

Legacy file locks and new registered directory locks do NOT coordinate with each other.
Before any future guard change, independently fence every legacy and new single/range/daily
entrypoint and scheduler/manual caller under one operational maintenance boundary. Acquire and
retain existing legacy locks in fixed daily->range->single order throughout any authorized
new write, then use new registered locks as well; abort on any inode replacement or competing
holder. Old code does not validate lock inode identity, so stable paths and control of all
launchers are a necessary assumption, not a guarantee this checker can provide.
The cross-generation supervisor/admission is implemented in dashboard_execution.py with
all six held locks and one-use, mode-bound permits. Its behavioral and isolated PostgreSQL
validation evidence must be reviewed before any real apply permit is created.
Returning to legacy write paths requires a fresh DB/state reconciliation and approval;
returning only a known-good read-only Web view is a separate operation.

## Validation provenance

Original 101 isolated tests remain covered. Additional identity and migration observation tests
use artificial private fixtures only. The PostgreSQL harness pin must advance to the reviewed
source commit, with exact dependency content/modes and ancestry rechecked; product edits are
not accepted merely by updating an expected hash. The new identity helper is exercised on
real disposable PostgreSQL connections, including DB/user/READ ONLY mismatch rejection.
Live databases must never be used for fault injection.

## Accepted external findings and pending scope

User-provided Ubuntu audit: SSH local-only forwarding to 127.0.0.1:5432, maxsessions0,
no PTY/agent/X11/remote/streamlocal forwarding; root-owned key registry; dedicated SELECT role,
no permanent DDL/privileged roles/writable SECURITY DEFINER. PUBLIC TEMP is explicitly accepted.
Other-database HBA restrictions remain UNKNOWN; no other DB connections are attempted.
Effective SSH audit was for client192.168.0.50; actual tunnel source must be correlated.
2026-12-02 BWK1-12 have master/payout with NULL payouts and no details/weather. Preserve these
rows exactly; likely venue cancellation is NOT an official confirmed reason (UNKNOWN).
STEP7 must periodically re-audit historical days for late additions/corrections, stopping on
changed/destination_only rather than automatic UPDATE/DELETE.
