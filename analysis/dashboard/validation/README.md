# Explicit opt-in isolated PostgreSQL validation

No harness is run by default test discovery. Live credentials and databases are never used for fault injection.

## Pinned source and regression baseline

The reviewed product/test checkpoint is `98c6a2b71ec36ab28de1452645197b0871aa9491` (tree `1f8639d2ff66032bc69fc273c997c5222bcf2812`).
`pg_isolated_rehearsal.py` checks all51 dependency paths, bytes and executable modes against this commit before initdb.
Validation tooling is excluded, so a descendant harness-only commit is allowed; product/test differences stop execution.
The original162 unit cases remain, plus45 policy/signature/previous-runtime cases:207 in total (including8 shared settings cases).
The previous65 isolated PostgreSQL controller/SQL/backup/slot checks remain valid for unchanged transaction and comparison code.
STEP7-A does not repeat that unaffected group; it runs the expanded full-CLI path below because admission/fencing changed.
Hashes identify tested inputs and never replace behavioral tests.

## Full permit and daily-policy PostgreSQL path

```text
python3 -B analysis/dashboard/validation/permit_cli_isolated.py --run-isolated --source-commit 98c6a2b71ec36ab28de1452645197b0871aa9491
```

This exports28 committed product files, creates a private `/tmp/boat-permit-pg-*` Unix-only PostgreSQL17 cluster,
and invokes the real permit supervisor and real PHP single/prepare/apply entry points. Fixture devdb/boatrace_analysis
names exist ONLY inside the newly initialized cluster. Source transport is a localhost fixture proxy, not live SSH.
Existing PG environment defaults are removed; fixture directories are0700, no live authentication is imported.
The writer has only SELECT/INSERT on fixture target tables. Fixture administrator mutations are confined to that cluster.

The14 checks include source/target changes after approval, consumed-permit rejection, signed daily audit through nine locks,
late-detail INSERT, duplicate completion, the next successful event after a commit, failed acquisition, and real COMMIT reply loss.
An owned Unix pgwire relay receives actual CommandComplete(COMMIT), then closes before forwarding it. An independent connection
confirms the commit, while the product leaves pending state and refuses retry with zero additional connections.
No adapter pretends a commit occurred. This is not a live network/SSH authentication fault test.

The harness checks exact postmaster data path/UID/root inode before stopping ONLY its disposable instance and deleting its own
/tmp directory. Uncertain cleanup retains the root for investigation. Evidence (including FAIL attempts) goes to a new private
`/home/miyazaki/boatrace-dashboard-validation/*-permit-cli-*` directory; ephemeral fixture signing keys are removed with /tmp.
Source product files are immutable during a run; logs/artificial snapshots/receipts never belong in Git.

## Separate controller and slot rehearsal

```text
python3 -B analysis/dashboard/validation/pg_isolated_rehearsal.py --run-isolated
```

This uses a distinct private Unix-only cluster, port25479, fixture-only roles, isolated PDO identity guards, real transaction
controller functions and INSERT/full-column comparisons. Some preparation/range adapters are injected, so this group is separate
from full-CLI coverage. The two independent deployment slots export the SAME pinned commit: they test manifest/switch/rollback
mechanics, not historical-version compatibility. Its dump is artificial. No service, scheduler, real DB, SSH, Git mutation or
package operation occurs. Default product execution guards are never disabled; no automatic pending-state repair exists.
