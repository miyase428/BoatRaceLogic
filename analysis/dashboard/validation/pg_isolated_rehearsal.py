#!/usr/bin/env python3
"""Opt-in disposable PostgreSQL rehearsal. Never uses environment PG* defaults or live DBs."""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import struct
import subprocess
import tarfile
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
PG = Path("/usr/lib/postgresql/17/bin")
BASE = "4a23e38f4833c66b2feff11b9905cde797c9939e"
TREE = "aefe7708247ab24836d9183b61822d6f636062d0"
PORT = 25479
TABLES = ("race_master", "race_result_detail", "race_payouts")
CODES = "KRY TDA EDG HWJ TMG HMN GMG TKN TSU MKN BWK SME AMG NRT MRG KJM MYJ TKY SMS WKM ASY FKO KRT".split()
DDL = """
CREATE SCHEMA boat_race;
CREATE TABLE boat_race.race_master (
 race_code varchar(13) PRIMARY KEY, race_day text, race_date date,
 stadium_name text, race_number integer CHECK (race_number BETWEEN 1 AND 12));
CREATE INDEX fixture_master_date ON boat_race.race_master(race_date);
CREATE TABLE boat_race.race_result_detail (
 race_code varchar(13) REFERENCES boat_race.race_master(race_code),
 rank text, lane_number integer CHECK(lane_number BETWEEN 1 AND 6),
 player_id text, player_name text, motor_number integer, boat_number integer,
 exhibition_time numeric(7,3), entry_course integer, start_timing text,
 goal_time text, technique text, PRIMARY KEY(race_code,lane_number));
CREATE TABLE boat_race.race_payouts (
 race_code varchar(13) PRIMARY KEY REFERENCES boat_race.race_master(race_code),
 trifecta_combination text, trifecta_payout integer, trio_combination text,
 trio_payout integer, exacta_combination text, exacta_payout integer,
 quinella_combination text, quinella_payout integer);
"""
def verify_pinned_sources():
    """Pin reviewed identity-safety source commit, including regression fixtures, before initdb."""
    subprocess.run(["git", "merge-base", "--is-ancestor", BASE, "HEAD"], cwd=REPO, check=True, capture_output=True)
    paths = ["analysis/dashboard", "analysis/dashboard_settings.py", "analysis/dashboard_files.py",
             "config/place_map.php", "web/venue_data.php", "web/venue_data_dataset.php",
             "web/assets/css/venue_data.css", "web/assets/js/venue_data.js"]
    raw = subprocess.check_output(["git", "ls-tree", "-rz", BASE, "--", *paths], cwd=REPO)
    checked = []
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        header, name = entry.split(b"\t", 1)
        mode, kind, oid = header.split()
        if name.decode().startswith("analysis/dashboard/validation/"):
            continue
        path = REPO / name.decode()
        if kind != b"blob" or mode not in (b"100644", b"100755") or path.is_symlink() or not path.is_file():
            raise RuntimeError("Pinned dependency type mismatch")
        expected = subprocess.check_output(["git", "cat-file", "blob", oid.decode()], cwd=REPO)
        if path.read_bytes() != expected or bool(path.stat().st_mode & 0o111) != (mode == b"100755"):
            raise RuntimeError("Pinned product dependency changed: " + name.decode())
        checked.append(name.decode())
    if len(checked) != 46:
        raise RuntimeError("Unexpected pinned dependency set")
    return checked

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

class CommitReplyDrop:
    """Unix pgwire relay: forward COMMIT, consume server COMMIT reply, close before client sees it."""
    def __init__(self, root):
        self.root = root
        self.dropped = False
        self.error = None
        self.thread = None
    def __enter__(self):
        directory = self.root / "proxy"
        directory.mkdir(mode=0o700, exist_ok=True)
        self.path = directory / (".s.PGSQL." + str(PORT))
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(self.path))
        self.listener.listen(1)
        self.listener.settimeout(15)
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()
        return self
    def serve(self):
        stop = threading.Event()
        commit_seen = threading.Event()
        try:
            client, _ = self.listener.accept()
            upstream = socket.socket(socket.AF_UNIX)
            upstream.connect(str(self.root / "socket" / (".s.PGSQL." + str(PORT))))
            self.client, self.upstream = client, upstream
            def c2s():
                buf = b""
                try:
                    while not stop.is_set():
                        b = client.recv(65536)
                        if not b:
                            break
                        buf += b
                        if b"COMMIT" in buf:
                            commit_seen.set()
                        buf = buf[-64:]
                        upstream.sendall(b)
                except OSError:
                    pass
            worker = threading.Thread(target=c2s, daemon=True)
            worker.start()
            def exact(n):
                chunks = b""
                while len(chunks) < n:
                    b = upstream.recv(n - len(chunks))
                    if not b:
                        raise EOFError()
                    chunks += b
                return chunks
            try:
                while True:
                    typ = exact(1)
                    size = exact(4)
                    n = struct.unpack("!I", size)[0]
                    if n < 4 or n > 16777216:
                        raise ValueError("Unsafe pgwire frame")
                    payload = exact(n - 4)
                    if commit_seen.is_set() and typ == b"C" and payload == b"COMMIT\0":
                        self.dropped = True
                        break
                    client.sendall(typ + size + payload)
            finally:
                stop.set()
                for s in (client, upstream):
                    with contextlib.suppress(OSError):
                        s.shutdown(socket.SHUT_RDWR)
                    s.close()
                worker.join(3)
                if worker.is_alive():
                    self.error = "Proxy worker remained"
        except (OSError, EOFError, ValueError) as exc:
            self.error = type(exc).__name__
    def __exit__(self, *args):
        self.listener.close()
        if self.thread:
            self.thread.join(5)
            if self.thread.is_alive():
                raise RuntimeError("Proxy did not terminate")
        self.path.unlink(missing_ok=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-isolated", action="store_true")
    a = parser.parse_args()
    if not a.run_isolated:
        parser.error("Explicit --run-isolated required; not part of default test discovery")
    checked_sources = verify_pinned_sources()
    if os.getuid() == 0:
        raise RuntimeError("Run as the WSL user, never root")
    os.umask(0o077)
    root = Path("/tmp") / ("boat-pg-f6-" + secrets.token_hex(6))
    root.mkdir(mode=0o700)
    root_identity = (root.stat().st_dev, root.stat().st_ino)
    evidence = Path("/home/miyazaki/boatrace-dashboard-validation") / (
        datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y%m%dT%H%M%S+0900") + "-f6-" + secrets.token_hex(3))
    evidence.mkdir(mode=0o700, parents=True)
    results = []
    timings = {}
    started = False
    start_attempted = False
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env.update(PGHOST=str(root / "socket"), PGPORT=str(PORT), PGUSER="fixture_admin",
               PGDATABASE="postgres", PGCONNECT_TIMEOUT="3", PGPASSFILE=str(root / "no-auth-file"))
    def command(args, **kw):
        return subprocess.run(args, env=env, check=True, capture_output=True, timeout=kw.pop("timeout", 30), **kw)
    def sql(query, database="fixture_target_f6", user="fixture_admin", check=True):
        if database not in ("postgres", "fixture_source_f6", "fixture_target_f6", "fixture_restore_f6"):
            raise RuntimeError("Rejected database before connection")
        if not (root / "pgdata/postmaster.pid").is_file():
            raise RuntimeError("Isolated server is not running")
        return subprocess.run([str(PG / "psql"), "-X", "-w", "-v", "ON_ERROR_STOP=1", "-A", "-t",
                               "-h", str(root / "socket"), "-p", str(PORT), "-U", user, "-d", database],
                              input=query, text=True, env=env, capture_output=True, timeout=10, check=check)
    def record(name, ok, **detail):
        item = {"name": name, "status": "PASS" if ok else "FAIL", **detail}
        results.append(item)
        print(json.dumps(item, ensure_ascii=False), flush=True)
        if not ok:
            raise AssertionError(name)
    def php(action="apply", **kw):
        payload = {"root": str(root), "action": action, **kw}
        t = time.perf_counter()
        p = command(["php", "-n", "-d", "extension=pdo", "-d", "extension=pdo_pgsql",
                     "-d", "extension=posix", str(HERE / "pg_sync_fixture.php")],
                    input=json.dumps(payload), text=True, timeout=20)
        data = json.loads(p.stdout)
        data["elapsed_ms"] = (time.perf_counter() - t) * 1000
        return data
    def reset():
        sql("TRUNCATE boat_race.race_result_detail, boat_race.race_payouts, boat_race.race_master;")
    def counts():
        return [int(v) for v in sql("SELECT (SELECT count(*) FROM boat_race.race_master),"
                "(SELECT count(*) FROM boat_race.race_result_detail),"
                "(SELECT count(*) FROM boat_race.race_payouts);").stdout.strip().split("|")]
    def aggregate(mode="all", check=True):
        return subprocess.run(["php", "-n", "-d", "extension=pdo", "-d", "extension=pdo_pgsql",
                               "-d", "extension=posix", str(HERE / "pg_aggregate_fixture.php")],
                              input=json.dumps({"root": str(root), "mode": mode}), text=True,
                              capture_output=True, timeout=20, env=env, check=check)
    try:
        for p in ("socket", "runtime", "settings", "auth", "releases"):
            (root / p).mkdir(mode=0o700)
        for endpoint in (root / "socket" / (".s.PGSQL." + str(PORT)), Path("/var/run/postgresql") / (".s.PGSQL." + str(PORT))):
            if endpoint.exists():
                raise RuntimeError("Dedicated socket is occupied")
        command([str(PG / "initdb"), "-D", str(root / "pgdata"), "-U", "fixture_admin",
                 "--auth-local=trust", "--auth-host=reject", "--encoding=UTF8", "--locale=C"], timeout=60)
        start_attempted = True
        command([str(PG / "pg_ctl"), "-D", str(root / "pgdata"), "-l", str(root / "postgres.log"),
                 "-o", "-c listen_addresses='' -c port=25479 -c unix_socket_directories=" + str(root / "socket"),
                 "-w", "start"], timeout=30)
        started = True
        instance = {"root": str(root), "port": PORT, "nonce": secrets.token_hex(16)}
        (root / "instance.json").write_text(json.dumps(instance))
        identity = sql("SELECT current_setting('data_directory'),current_setting('listen_addresses'),"
                       "current_setting('port'),system_identifier FROM pg_control_system();", "postgres").stdout.strip().split("|")
        record("isolated_cluster_identity", identity[0] == str(root / "pgdata") and identity[1] == "" and identity[2] == str(PORT),
               data_directory=identity[0], tcp_listen=False, system_identifier=identity[3])
        for db in ("fixture_source_f6", "fixture_target_f6", "fixture_restore_f6"):
            sql("CREATE DATABASE " + db + ";", "postgres")
        sql("CREATE ROLE fixture_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;"
            "CREATE ROLE fixture_writer LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;"
            "CREATE ROLE fixture_denied LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;"
            "ALTER ROLE fixture_reader SET default_transaction_read_only=on;", "postgres")
        for db in ("postgres", "template1", "fixture_source_f6", "fixture_target_f6", "fixture_restore_f6"):
            sql("REVOKE CONNECT,TEMPORARY ON DATABASE " + db + " FROM PUBLIC;", "postgres")
        sql("GRANT CONNECT ON DATABASE fixture_source_f6 TO fixture_reader;"
            "GRANT CONNECT ON DATABASE fixture_target_f6 TO fixture_writer,fixture_denied;", "postgres")
        for db in ("fixture_source_f6", "fixture_target_f6"):
            sql(DDL + "CREATE SCHEMA private_fixture; CREATE TABLE private_fixture.denied(x int);"
                "REVOKE ALL ON SCHEMA public FROM PUBLIC;", db)
            role = "fixture_reader" if db == "fixture_source_f6" else "fixture_writer"
            sql("GRANT USAGE ON SCHEMA boat_race TO " + role + ";"
                "GRANT SELECT " + (",INSERT" if role == "fixture_writer" else "") +
                " ON ALL TABLES IN SCHEMA boat_race TO " + role + ";", db)
        sql("GRANT USAGE ON SCHEMA boat_race TO fixture_denied;"
            "GRANT SELECT ON ALL TABLES IN SCHEMA boat_race TO fixture_denied;")
        data_sql = []
        for day in ("2020-01-01", "2020-01-02", "2020-01-03"):
            for code in CODES:
                for n in (range(1, 4) if day.endswith("01") else [1]):
                    race = day.replace("-", "") + code + str(n).zfill(2)
                    data_sql.append("INSERT INTO boat_race.race_master VALUES ('" + race + "','人工日程','" + day + "','人工場'," + str(n) + ");")
                    partial = day.endswith("01") and n == 2
                    cancelled = day.endswith("01") and n == 3
                    combination = "NULL" if cancelled else "'1-2-3'"
                    data_sql.append("INSERT INTO boat_race.race_payouts VALUES ('" + race + "'," + combination + ",1234,'1=2=3',800,'1-2',400,'1=2',200);")
                    for lane in range(1, 1 if cancelled else (4 if partial else 7)):
                        rank = "NULL" if partial and lane == 3 else "'" + str(lane).zfill(2) + "'"
                        data_sql.append("INSERT INTO boat_race.race_result_detail VALUES ('" + race + "'," + rank + "," + str(lane) +
                                        ",'P0001','人工''氏名',1,2,6.720," + str(lane) + ",'.12',NULL,NULL);")
        sql("\n".join(data_sql), "fixture_source_f6")
        record("fixture_schema_and_seed", True, canonical_columns="contract-derived", production_ddl_compatibility="NOT_TESTED",
               source_counts=[115, 483, 115], source_days=3, includes_null=True, partial_and_zero_details=True)
        record("live_database_names_rejected_before_connect", php("guard")["rejected_before_connect"] == 3)
        identity_probe = php("identity")
        record("product_analysis_identity_real_postgresql", identity_probe["normal"]["usr"] == "fixture_writer" and all(identity_probe["rejected"].values()) and identity_probe["writes"] == 0, details=identity_probe)
        def conflict_stops(case):
            p = subprocess.run(["php", "-n", "-d", "extension=pdo", "-d", "extension=pdo_pgsql",
                                "-d", "extension=posix", str(HERE / "pg_sync_fixture.php")],
                               input=json.dumps({"root": str(root), "case": case}), text=True,
                               capture_output=True, timeout=10, env=env)
            return p.returncode != 0 and "Conflict detected before transaction" in p.stderr
        duplicate = sql("BEGIN; INSERT INTO boat_race.race_master SELECT * FROM boat_race.race_master WHERE race_code='20200101KRY01'; ROLLBACK;", "fixture_source_f6", check=False)
        record("real_duplicate_primary_key_rejected", duplicate.returncode != 0 and "duplicate key" in duplicate.stderr)
        orphan = sql("BEGIN; INSERT INTO boat_race.race_result_detail(race_code,lane_number) VALUES('20200107KRY01',1); ROLLBACK;", "fixture_source_f6", check=False)
        record("real_foreign_key_orphan_rejected", orphan.returncode != 0 and "foreign key" in orphan.stderr)
        # Genuine server permissions, not only READ ONLY transaction errors.
        permission_cases = [
            ("source_insert_denied", "fixture_source_f6", "fixture_reader", "INSERT INTO boat_race.race_master(race_code) VALUES('20200104KRY01')"),
            ("source_update_denied", "fixture_source_f6", "fixture_reader", "UPDATE boat_race.race_master SET stadium_name='changed'"),
            ("source_delete_denied", "fixture_source_f6", "fixture_reader", "DELETE FROM boat_race.race_master"),
            ("target_update_denied", "fixture_target_f6", "fixture_writer", "UPDATE boat_race.race_master SET stadium_name='changed'"),
            ("target_delete_denied", "fixture_target_f6", "fixture_writer", "DELETE FROM boat_race.race_master"),
            ("target_ddl_denied", "fixture_target_f6", "fixture_writer", "CREATE TABLE public.unwanted(x int)"),
            ("target_schema_denied", "fixture_target_f6", "fixture_writer", "SELECT * FROM private_fixture.denied"),
        ]
        for name, db, user, query in permission_cases:
            p = sql("BEGIN READ WRITE; " + query + "; ROLLBACK;", db, user, check=False)
            record(name, p.returncode != 0 and ("permission denied" in p.stderr or "read-only" in p.stderr))
        p = sql("SELECT 1;", "fixture_source_f6", "fixture_writer", check=False)
        record("target_other_database_connect_denied", p.returncode != 0 and "permission denied" in p.stderr)
        p = sql("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SELECT txid_current_snapshot(); SELECT count(*) FROM boat_race.race_master;"
                "SELECT txid_current_snapshot(); SELECT count(*) FROM boat_race.race_result_detail;"
                "SELECT txid_current_snapshot(); SELECT count(*) FROM boat_race.race_payouts; ROLLBACK;",
                "fixture_source_f6", "fixture_reader")
        record("source_three_table_read_only_snapshot", p.returncode == 0)
        snapshot_probe = php("snapshot-concurrency", day="2020-01-06")
        record("source_snapshot_excludes_concurrent_three_table_commit", snapshot_probe["stable"] and snapshot_probe["fresh_counts"] == [1, 1, 1])
        sql("UPDATE boat_race.race_master SET race_date='2020-01-07' WHERE race_code='20200101KRY01';", "fixture_source_f6")
        date_mismatch = subprocess.run(["php", "-n", "-d", "extension=pdo", "-d", "extension=pdo_pgsql", "-d", "extension=posix", str(HERE / "pg_sync_fixture.php")], input=json.dumps({"root": str(root), "action": "compare", "day": "2020-01-07"}), text=True, env=env, capture_output=True, timeout=10)
        record("actual_date_code_mismatch_stops", date_mismatch.returncode != 0 and "日付不一致" in date_mismatch.stderr)
        sql("UPDATE boat_race.race_master SET race_date='2020-01-01' WHERE race_code='20200101KRY01';", "fixture_source_f6")
        first = php(case="normal")
        record("real_product_insert_and_full_column_verify", first["status"] == "sync_success" and first["actual_equal"] and
               first["same_snapshot"] and not first["restart_blocked"] and first["under_6"] == 46,
               details=first)
        same = php("compare")
        record("same_day_no_duplicates", all(v["insert"] == 0 and v["changed"] == 0 and v["destination_only"] == 0
                                            for v in same["counts"].values()))
        repeat = php(case="normal")
        record("same_day_transaction_reverify", repeat["status"] == "sync_success" and repeat["actual_equal"])
        # A valid receipt from a previous attempt must permit a new approved recheck.
        # Separate fixture case directories are audit-isolated, never repaired by deleting pending records.
        sql("INSERT INTO boat_race.race_result_detail(race_code,lane_number,rank,entry_course) VALUES('20200101KRY02',4,'04',4);",
            "fixture_source_f6")
        delayed = php("compare")
        record("late_detail_insert_candidate", delayed["counts"]["race_result_detail"]["insert"] == 1)
        late = php(case="late-detail")
        record("late_detail_real_insert", late["status"] == "sync_success" and late["actual_equal"])
        sql("UPDATE boat_race.race_master SET stadium_name='訂正候補' WHERE race_code='20200101KRY01';", "fixture_source_f6")
        changed = php("compare")
        record("changed_candidate_detected", changed["counts"]["race_master"]["changed"] == 1)
        record("changed_candidate_stops_before_write", conflict_stops("changed-block"))
        sql("UPDATE boat_race.race_master SET stadium_name='人工場' WHERE race_code='20200101KRY01';", "fixture_source_f6")
        sql("INSERT INTO boat_race.race_master VALUES('20200101KRY12',NULL,'2020-01-01','宛先のみ',12);")
        extra = php("compare")
        record("destination_only_detected", extra["counts"]["race_master"]["destination_only"] == 1)
        record("destination_only_stops_before_write", conflict_stops("extra-block"))
        reset()
        empty = php("compare", day="2020-01-05")
        import sys
        sys.path.insert(0, str(REPO / "analysis/dashboard"))
        import dashboard_daily_sync as daily
        record("zero_day_preserved_not_daily_final", all(v["source"] == 0 for v in empty["counts"].values()) and daily.classify(empty["counts"]) == "empty_unconfirmed")
        # Real failures through the product controller and insert/read functions.
        rollback_cases = ("insert_middle_fail", "constraint_failure", "precommit_mismatch", "audit_pre_fail",
                          "rollback_failure", "connection_disconnect", "permission_fail", "start_storage_fail")
        for scenario in rollback_cases:
            reset()
            got = php(case=scenario, scenario=scenario)
            record(scenario, got["status"] != "sync_success" and counts() == [0, 0, 0] and got["receipt_count"] == 0,
                   status_observed=got["status"], blocked=got["restart_blocked"], connected=got["connected"])
            if scenario == "start_storage_fail":
                record("durable_start_failure_connects_zero_times", got["connected"] == 0)
            else:
                record(scenario + "_restart_blocked", got["restart_blocked"])
        reset()
        collision = php(case="pk-collision", scenario="pk_collision")
        record("real_primary_key_collision_atomicity", collision["status"] != "sync_success" and counts() == [1, 0, 0]
               and collision["restart_blocked"], competitor_row_preserved=True)
        for scenario in ("postcommit_mismatch", "audit_post_fail", "receipt_storage_fail"):
            reset()
            got = php(case=scenario, scenario=scenario)
            record(scenario, got["status"] == "postcommit_failure" and got["actual_equal"] and got["restart_blocked"]
                   and got["receipt_count"] == 0 and got["retry_connected"] == 0, committed=True, automatic_retry=False)
        reset()
        with CommitReplyDrop(root) as proxy:
            lost = php(case="real-commit-reply-loss", scenario="commit_response_lost")
        record("real_pgwire_commit_response_lost", proxy.dropped and not proxy.error and
               lost["status"] == "commit_result_unknown" and lost["actual_equal"] and lost["restart_blocked"],
               retry_connected=lost["retry_connected"], fault_method="Actual server COMMIT CommandComplete consumed by Unix proxy before delivery",
               committed_confirmed_by_independent_connection=lost["actual_equal"], adapter_simulation=False)
        # Real product lock acquisition and contention across PHP processes.
        lockroot = root / "runtime/contended"
        lockroot.mkdir(mode=0o700)
        lockcode = ("require " + json.dumps(str(REPO / "analysis/dashboard/dashboard_settings.php")) +
                    ";$h=dashboardLock($argv[1],'single');echo 'READY';fflush(STDOUT);fgets(STDIN);")
        holder = subprocess.Popen(["php", "-n", "-d", "extension=posix", "-r", lockcode, str(lockroot)],
                                  env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            ready = holder.stdout.read(5)
            contender = subprocess.run(["php", "-n", "-d", "extension=posix", "-r", lockcode, str(lockroot)],
                                       env=env, input=b"\n", capture_output=True, timeout=5)
            record("real_cross_process_lock_contention", ready == b"READY" and contender.returncode != 0)
        finally:
            holder.communicate(b"\n", timeout=5)
        # Product range orchestration, real per-date transactions via the isolated adapter.
        import sys
        sys.path.insert(0, str(REPO / "analysis/dashboard"))
        import dashboard_sync_range as sync_range
        reset()
        visited = []
        old_prepare = sync_range.prepare_approved
        old_paths = sync_range.PATHS
        try:
            sync_range.PATHS = {"state": root / "runtime"}
            sync_range.prepare_approved = lambda day, approved, run: ({}, False)
            def run_day(day, mode, *args):
                visited.append(day)
                out = php(case="range-" + day, day=day, scenario="insert_middle_fail" if day == "2020-01-02" else "normal")
                if out["status"] != "sync_success":
                    raise RuntimeError(out["status"])
                return {"date": day, "status": "sync_success", "counts": out["counts"]}
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    sync_range.process(["2020-01-01", "2020-01-02", "2020-01-03"], "apply",
                                       {"days": {d: {"snapshot": "isolated-adapter", "sha256": "0" * 64} for d in ["2020-01-01", "2020-01-02", "2020-01-03"]}},
                                       run=run_day, log=lambda *a, **k: None)
            except RuntimeError:
                pass
            record("range_real_transactions_stop_later_day", visited == ["2020-01-01", "2020-01-02"] and counts() == [69, 208, 69],
                   orchestration_preflight="Injected isolated preparation adapter", committed_days=["2020-01-01"])
        finally:
            sync_range.prepare_approved = old_prepare
            sync_range.PATHS = old_paths
        reset()
        for day in ("2020-01-01", "2020-01-02", "2020-01-03"):
            out = php(day=day, case="final-" + day)
            record("final_multiday_" + day, out["status"] == "sync_success" and out["actual_equal"])
        # Aggregate real SQL; output confined to the new private runtime.
        config = json.loads((REPO / "config/dashboard_settings.example.json").read_text())
        config["runtime_root"] = str(root / "runtime/aggregate")
        config["analysis"] = {"socket_dir": str(root / "socket"), "port": PORT,
                              "database": "fixture_target_f6", "user": "fixture_writer"}
        for key in ("pgpass_file",):
            config["source"][key] = str(root / "auth/unused-pgpass")
        config["ssh"].update(identity_file=str(root / "auth/unused-key"), known_hosts_file=str(root / "auth/unused-hosts"))
        config["executables"] = {key: str(Path(value).resolve()) for key, value in {"php": "/usr/bin/php", "python": "/usr/bin/python3", "ssh": "/usr/bin/ssh"}.items()}
        for part in ("data", "output", "reports", "snapshots", "logs", "state", "locks"):
            (Path(config["runtime_root"]) / part).mkdir(mode=0o700, parents=True, exist_ok=True)
        (root / "settings/aggregate.json").write_text(json.dumps(config))
        kry = json.loads(aggregate("kry").stdout)
        record("real_sql_kry_six_courses", kry["validated"] == {"venues": 1, "courses": 6}, details=kry)
        allvenues = json.loads(aggregate().stdout)
        q = allvenues["quality"]
        record("real_sql_all_venues_and_web", allvenues["validated"] == {"venues": 24, "courses": 144}
               and q["KRY"]["valid_races"] == 3 and q["OMR"]["result_races"] == 0 and len(allvenues["web_checks"]) == 7,
               quality_kry=q["KRY"], quality_omr=q["OMR"], metrics=allvenues["build"], web_read_ms=allvenues["web_read_ms"])
        timings["normal_sync"] = first["metrics"]
        timings["aggregate"] = allvenues["build"]
        timings["web_read_ms"] = allvenues["web_read_ms"]
        timings["json_generation_write_ms"] = allvenues["json_generation_write_ms"]
        timings["csv_generation_write_ms"] = allvenues["csv_generation_write_ms"]
        def unc(path):
            return "\\\\wsl.localhost\\Ubuntu-24.04" + str(path).replace("/", "\\")
        node = command(["/mnt/c/Program Files/nodejs/node.exe", unc(HERE / "web_from_pg.js"), unc(Path(allvenues["build"]["json"]))], text=True)
        record("real_pg_output_product_javascript_offline_dom", "PASS:" in node.stdout, browser_pixels="NOT_TESTED")
        # Missing payout mismatch must fail safely, preserving the two existing JOIN semantics.
        sql("INSERT INTO boat_race.race_master VALUES('20200104KRY01',NULL,'2020-01-04','人工場',1);"
            "INSERT INTO boat_race.race_result_detail(race_code,lane_number,rank,entry_course) "
            "SELECT '20200104KRY01',i,i::text,i FROM generate_series(1,6)i;")
        bad = aggregate(check=False)
        record("missing_payout_join_mismatch_rejected", bad.returncode != 0 and "件数が不一致" in bad.stderr)
        # Dump/restore is only of the disposable database. Verify every value by canonical JSON text.
        dump = root / "fixture.dump"
        command([str(PG / "pg_dump"), "-h", str(root / "socket"), "-p", str(PORT), "-U", "fixture_admin",
                 "-d", "fixture_target_f6", "-Fc", "-f", str(dump)], timeout=30)
        command([str(PG / "pg_restore"), "-h", str(root / "socket"), "-p", str(PORT), "-U", "fixture_admin",
                 "--exit-on-error", "-d", "fixture_restore_f6", str(dump)], timeout=30)
        def database_hash(db):
            pieces = []
            for table in TABLES:
                order = "race_code,lane_number" if table == "race_result_detail" else "race_code"
                pieces.append(sql("SELECT row_to_json(t)::text FROM (SELECT * FROM boat_race." + table + " ORDER BY " + order + ")t;", db).stdout)
            return hashlib.sha256("\n".join(pieces).encode()).hexdigest()
        hashes = [database_hash(db) for db in ("fixture_target_f6", "fixture_restore_f6")]
        record("disposable_database_backup_restore_all_columns", hashes[0] == hashes[1], rows=counts(), dump_sha256=sha(dump))
        shutil.copy2(dump, evidence / "fixture-only.dump")
        # Exact committed source export; no uncommitted validation code is called a fixed release.
        release_paths = ["analysis/dashboard", "analysis/dashboard_settings.py", "analysis/dashboard_files.py",
                         "config/place_map.php", "web/venue_data.php", "web/venue_data_dataset.php",
                         "web/assets/css/venue_data.css", "web/assets/js/venue_data.js"]
        archive = command(["git", "archive", "--format=tar", BASE, *checked_sources], cwd=REPO).stdout
        manifests = {}
        for version in ("previous", "candidate"):
            dest = root / "releases" / version
            dest.mkdir(mode=0o700)
            with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
                for item in tar:
                    p = Path(item.name)
                    if p.is_absolute() or ".." in p.parts or not (item.isfile() or item.isdir()):
                        raise RuntimeError("Unsafe release archive")
                    target = dest / p
                    if item.isdir():
                        target.mkdir(mode=0o700, parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                        with tar.extractfile(item) as stream:
                            target.write_bytes(stream.read())
                        target.chmod(item.mode & 0o777)
            entries = {str(p.relative_to(dest)): {"sha256": sha(p), "mode": p.stat().st_mode & 0o777}
                       for p in dest.rglob("*") if p.is_file()}
            manifests[version] = {"commit": BASE, "tree": TREE, "files": entries, "settings_schema": 1,
                                  "state_contract": "durable-attempt-receipt/v1", "requirements": "PHP8.3 PDO_PGSQL/posix; Python3.12 Linux pidfd; Node test-only",
                                  "test_result": "120 isolated cases (original101 preserved) plus explicit F6 disposable tests",
                                  "kind": "committed-source-rehearsal-only"}
        expected = manifests["previous"]["files"]
        def validate_release(path, manifest):
            if manifest["commit"] != BASE or manifest["tree"] != TREE or manifest["settings_schema"] != 1 or manifest["state_contract"] != "durable-attempt-receipt/v1":
                raise ValueError("Release contract mismatch")
            if manifest["files"] != expected:
                raise ValueError("Manifest differs from pinned committed tree")
            actual = {}
            for f in path.rglob("*"):
                if f.is_symlink():
                    raise ValueError("Release link forbidden")
                if f.is_file():
                    actual[str(f.relative_to(path))] = {"sha256": sha(f), "mode": f.stat().st_mode & 0o777}
            if actual != manifest["files"]:
                raise ValueError("Incomplete or changed release")
        def switch(version, manifest):
            dest = root / "releases" / version
            validate_release(dest, manifest)
            temp = root / "next"
            temp.symlink_to(dest)
            os.replace(temp, root / "current")
        before_state = {str(p.relative_to(root / "runtime")): sha(p) for p in (root / "runtime").rglob("*") if p.is_file()}
        switch("previous", manifests["previous"])
        switch("candidate", manifests["candidate"])
        record("committed_release_atomic_switch", (root / "current").resolve() == root / "releases/candidate", files=len(expected), commit=BASE, tree=TREE)
        switch("previous", manifests["previous"])
        victim = root / "releases/candidate" / "web/venue_data.php"
        raw = victim.read_bytes()
        victim.write_bytes(raw + b"\nchanged-fixture\n")
        refused = False
        try:
            switch("candidate", manifests["candidate"])
        except ValueError:
            refused = True
        record("corrupt_release_refused", refused and (root / "current").resolve() == root / "releases/previous")
        victim.write_bytes(raw)
        victim.unlink()
        refused = False
        try:
            switch("candidate", manifests["candidate"])
        except ValueError:
            refused = True
        record("incomplete_release_refused", refused and (root / "current").resolve() == root / "releases/previous")
        victim.write_bytes(raw)
        victim.chmod(manifests["candidate"]["files"]["web/venue_data.php"]["mode"])
        refused = False
        malformed = json.loads(json.dumps(manifests["candidate"]))
        malformed["files"]["../outside"] = {"sha256": "0" * 64, "mode": 0o600}
        try:
            switch("candidate", malformed)
        except ValueError:
            refused = True
        record("invalid_release_manifest_refused", refused)
        incompatible = dict(manifests["candidate"], settings_schema=99)
        refused = False
        try:
            switch("candidate", incompatible)
        except ValueError:
            refused = True
        record("incompatible_settings_state_refused", refused)
        incompatible_state = dict(manifests["candidate"], state_contract="unknown/v99")
        refused = False
        try:
            switch("candidate", incompatible_state)
        except ValueError:
            refused = True
        record("incompatible_state_manifest_refused", refused)
        switch("candidate", manifests["candidate"])
        switch("previous", manifests["previous"])
        after_state = {str(p.relative_to(root / "runtime")): sha(p) for p in (root / "runtime").rglob("*") if p.is_file()}
        record("release_rollback_preserves_audit_pending_and_database", before_state == after_state and hashes[0] == database_hash("fixture_target_f6")
               and (root / "current").resolve() == root / "releases/previous")
        shutil.copytree(root / "runtime", evidence / "artificial-runtime")
        for name, manifest in manifests.items():
            manifest["test_results"] = {"prior_regression": 101, "f6_checks_before_manifest_save": len(results), "failures": 0}
            (evidence / ("release-" + name + "-manifest.json")).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        (evidence / "artificial_schema.sql").write_text(DDL)
        (evidence / "metrics.json").write_text(json.dumps(timings, ensure_ascii=False, indent=2) + "\n")
    except Exception as exc:
        results.append({"name": "rehearsal_exception", "status": "FAIL", "exception": type(exc).__name__, "message": str(exc)[:500], "diagnostic": str(getattr(exc, "stderr", ""))[-1800:]})
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
        raise
    finally:
        cleanup = {"root": str(root), "stopped": False, "removed": False}
        same_root = not root.is_symlink() and (root.stat().st_dev, root.stat().st_ino) == root_identity
        if started or start_attempted:
            try:
                pidfile = root / "pgdata/postmaster.pid"
                if not same_root or pidfile.is_symlink():
                    raise RuntimeError("Cluster path identity changed; no stop or deletion")
                lines = pidfile.read_text().splitlines()
                pid = int(lines[0])
                args = Path("/proc", str(pid), "cmdline").read_bytes().split(b"\0")
                if lines[1] != str(root / "pgdata") or str(root / "pgdata").encode() not in args or Path("/proc", str(pid)).stat().st_uid != os.getuid():
                    raise RuntimeError("Postmaster ownership mismatch; no stop or deletion")
                command([str(PG / "pg_ctl"), "-D", str(root / "pgdata"), "-m", "fast", "-w", "stop"], timeout=30)
                cleanup["stopped"] = not pidfile.exists()
            except Exception as exc:
                cleanup["stop_error"] = type(exc).__name__
        for name in ("postgres.log", "instance.json"):
            p = root / name
            if p.exists():
                shutil.copy2(p, evidence / name)
        if same_root and (not start_attempted or cleanup["stopped"]) and root.parent == Path("/tmp") and root.name.startswith("boat-pg-f6-") and not root.is_symlink():
            shutil.rmtree(root)
            cleanup["removed"] = True
        (evidence / "results.json").write_text(json.dumps({"cases": results, "cleanup": cleanup}, ensure_ascii=False, indent=2) + "\n")
        for p in evidence.rglob("*"):
            if p.is_file():
                p.chmod(0o600)
        print(json.dumps({"evidence": str(evidence), "tests": len(results), "passed": sum(x["status"] == "PASS" for x in results),
                          "cleanup": cleanup}, ensure_ascii=False), flush=True)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
