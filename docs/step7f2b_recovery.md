# Windows / WSL bridge recovery preparation

No services, Windows tasks, timers, OS packages or authentication settings are
changed. The status command is read-only and cannot connect or activate:

    wsl.exe -d Ubuntu-24.04 -- bash -lc 'cd /home/miyazaki/src/BoatRaceLogic && python3 -B -m analysis.bridge_adapters --config config/bridge_adapters.example.json --status'

Use --root only for the separately approved private adapter/queue state directory.
Do not point a new writer at old runtime, release, backup or audit directories.

## Restart procedure after future operational approval

1. Start only Ubuntu-24.04 through the normal wsl.exe entry. Do not shut down other
   distributions. This change does not register automatic startup.
2. Read pg_lsclusters and expected PostgreSQL version/socket. If offline, stop;
   do not restart/initialize a database automatically. Service recovery needs
   its own approved operating procedure.
3. Check the existing dedicated ssh-agent and expected public fingerprint without
   displaying private keys, passphrase, .pgpass or agent credentials. If locked,
   use the previously reviewed unlock helper interactively once. Enter the
   passphrase only in the user's terminal; never log/store it. Do not remove it.
4. An agent socket from a dead WSL instance is stale. Discover only the approved,
   same-owner private socket and verify the expected key via ssh-add -l. Do not
   blindly source arbitrary agent shell files or choose another registered key.
5. Check durable channel/outbox attempts, queue running jobs, receiver generation
   holds and existing STEP7-A COMMIT holds before any action.
6. Re-fetch authenticated latest state with a new nonce. Reverify signature,
   epoch/sequence/expiry and all three independent scopes. No stale success cache.
7. A latest-read response-loss hold may be explicitly superseded by a fresh
   authenticated read; this does not bypass failed/latest-sequence verification.
8. A lost return ACK needs a challenged receiver receipt/full-object proof.
   Unknown/not-found does not permit retransmission. A lost DB COMMIT needs the
   existing read-only DB reconciliation procedure; never auto-retry or restore.
9. Skip completed immutable jobs. Unknown running jobs require evidence/operator
   resolution; new exhibitions create new generations. Do not reuse a morning
   input blindly for a late race.
10. Check scope/policy/backup freshness and expected local DB/user. Analysis never
    falls back to production DB or production HTTP.

## Unattended authentication choices (proposal only)

- Existing passphrase-protected WSL key + one manual unlock after WSL stop:
  smallest change, not fully unattended.
- Windows-agent sharing: requires reviewed bridge tools/access/service setup and
  explicit consent; Windows/WSL restart persistence must be measured.
- Separate tightly restricted unattended key: separate explicit approval,
  at-rest encryption review, dedicated account/forced operation/destination,
  revocation and audit. Do not alter the existing protected key.

No choice is configured here. The DB tunnel account's forwarding-only rights
cannot be assumed sufficient for notification/return operations.

## Environment preservation

Package inventory and private venv package lists are captured read-only.
apt list --upgradable uses cached metadata only, no apt update/install/upgrade.
The previous 39 figure is historical: this run records the actual cached list
without forcing it to that count. No wsl --shutdown, --terminate, --update,
service restart, system Python change or package install is performed.
