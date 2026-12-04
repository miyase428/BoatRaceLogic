# Explicit opt-in PostgreSQL validation

This directory contains test harnesses only. Default test discovery must not start PostgreSQL.
Run from Windows Codex through WSL2 as miyazaki:

```text
wsl.exe -d Ubuntu-24.04 -- python3 -B /home/miyazaki/src/BoatRaceLogic/analysis/dashboard/validation/pg_isolated_rehearsal.py --run-isolated
```

The driver pins product dependencies to bd4f5743739469ac24f02f27dadae5f12809917d.
A descendant harness commit is allowed only after all 49 reviewed dependency paths,
contents and executable modes match that commit exactly; changes are rejected before initdb.
It creates a fresh /tmp/boat-pg-f6-* cluster using existing PostgreSQL 17 binaries, port 25479,
a private Unix socket, listen_addresses='', and artificial fixture-only roles/databases.
PG environment defaults are removed. No SSH, tunnel, live database, live credentials,
system service command, Git mutation or package installation is used.

The PHP connector rejects live/unapproved database names before PDO construction and checks
the private root, postmaster data path, socket, database/user/port and Unix transport identity.
Local trust authentication is limited to this disposable cluster protected by 0700 directories;
this is NOT a proposal to change authentication on any existing cluster.

The actual product transaction controller, INSERT function, full-column comparison,
atomic records and lock functions are invoked as library functions with isolated adapters.
The product CLI guards remain unchanged. Preparation/source-read adapters and range orchestration
preflight are injected test adapters, not an end-to-end live CLI/SSH test.

COMMIT reply loss uses a Unix pgwire relay. It forwards COMMIT to PostgreSQL,
receives CommandComplete(COMMIT), closes before the client sees it, and verifies committed
data on an independent connection. Existing 101-case adapter tests remain a separate group.

The artificial DDL follows documented columns/keys but does not claim production type,
constraint, collation or schema compatibility. Source writer activity is performed only by
the fixture administrator to simulate concurrent commits/corrections/late details.
The sync writer itself has only SELECT/INSERT on the fixture target tables.

Release rehearsal exports 49 committed dependency files through git archive at the pinned commit.
Uncommitted harnesses are not represented as a fixed release. Two independent slots use
the SAME pinned version; this proves switch/integrity/rollback mechanics, not compatibility
between two historically different application releases.

Persistent evidence, artificial database dump, audit/attempt/receipt samples and generated
artificial JSON/CSV/HTML go only to /home/miyazaki/boatrace-dashboard-validation/*-f6-*,
never to the application checkout/runtime. Directories are 0700, files 0600.
The driver checks directory inode and exact postmaster data path/UID before stopping its own
cluster. If identity/stop is uncertain, it retains the directory for investigation rather
than deleting it. Each successful run stops the server and removes its own /tmp root.

Inspect results.json, metrics.json and release-*-manifest.json. A failed run is retained as
FAIL evidence; do not treat it as success. No automatic pending-state repair or retry exists.
Neither the sample dump nor trial runtime belongs in Git.

## Identity-safety baseline revision

The reviewed source checkpoint is bd4f5743739469ac24f02f27dadae5f12809917d (tree ee0417853a4ada108687f55b91cf063490edee53).
The reviewed49 dependency set includes the previous46 plus the execution supervisor, PHP session verifier and permit tests.
The semantic changes are the shared analysis identity check, its three PDO call sites,
updated aggregation adapter, and identity/legacy-state regression fixtures. The 101 original
cases and 19 new cases pass (120 total). Hashes are not substituted for these behavioral tests.
The harness invokes the product identity helper on real isolated PostgreSQL connections and
checks wrong expected database/user/socket/read-only mode; no live fault injection is used.
Only the committed dependency set is exported; validation tooling is excluded from that set.
The product guards remain active; the live-profile guard is never disabled in this harness.

## Limited execution revision

The reviewed source checkpoint now includes execution permits, PHP supervised-session checks,
continuous six-lock fencing and 42 additional authorization/process tests (162 total; original120 preserved).
The 49 dependency files are exact at the checkpoint above; hash changes do not replace behavioral tests.
The separate full-CLI fixture harness is explicit opt-in:

```text
python3 -B analysis/dashboard/validation/permit_cli_isolated.py --run-isolated --source-commit bd4f5743739469ac24f02f27dadae5f12809917d
```

It creates a new Unix-only cluster at /tmp/boat-permit-pg-* using existing PostgreSQL binaries.
Its devdb/boatrace_analysis names exist ONLY inside that private cluster. It passes artificial
single-use permits through the real Python supervisor, real PHP single/prepare/apply CLI,
full-column SQL verification and receipts. SSH is a localhost fixture proxy, not real SSH/auth.
It verifies source/target changes after approval stop apply, and rejects consumed permits.
It never imports live credentials or connects to existing clusters. Disposable server identity
is checked before stop/removal. Faults on production/existing analysis DBs are prohibited.
