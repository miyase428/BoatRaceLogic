# Single-day execution approval contract

Default: deny. The sole operational entry is `dashboard_execution.py --permit <private-file>`.
No environment flag or global enable config exists. Python daily/range/aggregation remain closed.
The PHP environment session path is only a reference: a live ancestor supervisor, matching PID
start time, consumed private permit hash, release/config hashes, single date/mode/expiry and all
six held lock identities must independently validate. Direct PHP or an invented environment value
cannot activate the product. Same-UID arbitrary code/file editing/direct SQL is outside this
operational approval boundary; no cryptographic proof of a human's intent is claimed.

A permit is external 0600 JSON `dashboard-execution-permit/v1`, with approval_id, mode, date,
not_before/expires_at (max one hour), release root/commit/tree/product-manifest SHA256, config
path/SHA256, exact source/analysis/SSH identities, reviewed legacy entry hashes and explicit
exclusive manual-launch boundary. Dry-run requires snapshot/manifest/insert_counts=null.
Apply additionally binds one snapshot hash, one manifest hash and three exact INSERT counts.
The file may be created only following explicit user approval for that mode. This task creates
real dry-run permits only. An apply proposal is not an execution permit and is not accepted.

The existing legacy code root may be0755, but must be caller-owned, symlink-free and not
group/world writable. No legacy chmod is performed. Secrets/permits/new runtime remain0600/0700.

All modes reject today/future dates, unsupported roles, hash/content/mode changes, expired or
malformed approvals, and unresolved product/execution attempts. The supervisor consumes the ID
with O_EXCL+fsync BEFORE SSH/DB activity. Reuse is denied even after a successful dry-run.
An interrupted/failed execution retains its attempt and blocks new execution until independently
reviewed, rather than automatically retrying. Dry-run receipt never means sync success.

The old daily->range->single order was inspected in the legacy sources. The supervisor acquires
all three existing files read-only, no creation/chmod/truncation, then the three new registered
lock directories in the same order. It pins parent/file/inode identities, checks them periodically
and at product checkpoints, and retains them until its owned process tree is reaped. Inherited
lock FDs remain in the subreaper during parent death and EOF-triggered cleanup. Replacement or
content/config/permit changes cause bounded child cleanup before lock release.
New single/prepare CLI entries borrow this verified continuous fence; they do not reacquire and
deadlock against their supervisor. Other new writer entrypoints still deny authorization.

Legacy dashboard_sync_20261128.php does not use locks: it is fixed to 2026-11-28 and rejects any
existing target data before INSERT. Its hash is pinned; it is included in running-process checks.
The old real-PG rollback test is also a non-locking temporary-DB writer and is pinned/blocked while running. Neither may be manually launched during the operational window. All old launchers and schedulers
must be reviewed and no uncontrolled writer may remain. An advisory lock cannot prevent an
arbitrary same-user direct SQL/script; if the operational boundary cannot be ensured, apply NO-GO.
No legacy file, state, scheduler or permission is modified to establish the fence.

Apply first runs the product read-only preparation again inside the fence, under the same apply
permit but a distinct apply-recheck session phase. Fresh full snapshot hash and INSERT counts
must equal the approved ones, including source/target/columns/schema/content. The approved
snapshot is not replaced. Then the existing single-day INSERT-only transaction performs its own
immediate target/hash checks, full precommit/postcommit comparison and durable product receipt.
Source and target use separate REPEATABLE READ READ ONLY snapshots; there is no cross-server
atomic snapshot or source write lock. A production change after the last source snapshot cannot
be universally excluded; later historical audits must detect it.

Runtime retains execution-attempt/receipt alongside product attempt/receipt and the new lock
registry. A failed final receipt publication is quarantined. Old receipts/manifests are not imported.
Rollback of code must preserve all new audit/pending state; old writers cannot be used to bypass
an unknown COMMIT. No automatic repair/delete/retry exists.

Tests distinguish adapter-only authorization tests, actual PHP session gates, the existing real
PostgreSQL fault harness, and a full product CLI harness against a freshly initialized Unix-only
cluster. The latter uses production-profile DB names ONLY inside that isolated server, guarded
by explicit private data-directory/process checks; SSH is a local fixture proxy, not a real SSH test.
Existing/live databases and credentials are never used for fault injection.
