"""Artificial fixtures only: no migrated sync CLI subprocess, DB, SSH or HTTP."""
import contextlib
import copy
import hashlib
import importlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
CODE = HERE.parent
sys.path.insert(0, str(CODE))
sys.path.insert(0, str(CODE.parent))
from dashboard_settings import load_settings, SettingsError
import dashboard_sync_range as ranges
import dashboard_daily_sync as daily
from dashboard_runtime import runtime_guard
from dashboard_diff_engine import plan
from dashboard_state import write_state

BLOCKED = "proc_open,exec,shell_exec,system,passthru,popen,fsockopen,pfsockopen,stream_socket_client,stream_socket_server,socket_create,curl_init,dl"
PHP_COMMAND = ["/usr/bin/php", "-n", "-d", "extension=posix",
               "-d", "disable_functions=" + BLOCKED, str(HERE / "php_fixture_harness.php")]
# Retain this narrow fixture executor; all synchronization Popen paths are denied.
FIXTURE_RUN = subprocess.run
DAY = "2026-11-28"

def fixture():
    return {
        "race_master": [{"race_code": "20261128KRY01", "race_date": DAY}],
        "race_result_detail": [{"race_code": "20261128KRY01", "lane_number": 1, "rank": "1"}],
        "race_payouts": [{"race_code": "20261128KRY01", "trifecta_payout": None}],
    }

def counts(insert=0, changed=0, extra=0, source=1):
    return {t: dict(source=source, destination=source-insert+extra,
                    insert=insert, changed=changed, destination_only=extra,
                    same=source-insert-changed) for t in fixture()}

class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dashboard-migration-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.checkout = self.base / "checkout"
        self.checkout.mkdir()
        self.config = json.loads((CODE.parents[1] / "config/dashboard_settings.example.json").read_text())
        self.config["runtime_root"] = str(self.base / "runtime")
        self.config["analysis"]["socket_dir"] = str(self.base / "fake-socket")
        self.config["source"]["pgpass_file"] = str(self.base / "private/pgpass")
        for k in ("identity_file", "known_hosts_file"):
            self.config["ssh"][k] = str(self.base / "private" / k)
        self.config["executables"] = {k: str(self.base / "fake-tools" / k) for k in ("python", "php", "ssh")}
        self.path = self.base / "config.json"
        self.save()
        # Only Python's actual sync child/network operations are blocked. PHP is
        # launched via a separate allowlisted harness method with -n and no PDO.
        self.net = patch.object(socket, "socket", side_effect=AssertionError("network forbidden"))
        self.child = patch.object(ranges.subprocess, "Popen", side_effect=AssertionError("sync process forbidden"))
        self.net.start(); self.child.start()
        self.addCleanup(self.net.stop); self.addCleanup(self.child.stop)

    def save(self):
        self.path.write_text(json.dumps(self.config))
        self.path.chmod(0o600)

    def php(self, **payload):
        # subprocess.run internally uses Popen: unpatch solely for the fixed
        # harness command (never any command produced by production code).
        with patch.object(subprocess, "Popen", self.child.temp_original):
            p = FIXTURE_RUN(PHP_COMMAND, input=json.dumps(payload), text=True, capture_output=True, timeout=5)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def both_settings(self):
        self.save()
        try:
            load_settings(self.path, checkout_root=self.checkout)
            py = True
        except SettingsError:
            py = False
        ph = self.php(action="settings", path=str(self.path), checkout=str(self.checkout))["ok"]
        self.assertEqual(py, ph)
        return py

    def test_python_php_settings_matrix(self):
        self.assertTrue(self.both_settings())
        original = copy.deepcopy(self.config)
        cases = [(k, None, None) for k in original]
        for section in ("analysis", "source", "ssh", "timeouts", "executables"):
            cases += [(section, k, None) for k in original[section]]
        for section, key, unused in cases:
            self.config = copy.deepcopy(original)
            if key is None: del self.config[section]
            else: del self.config[section][key]
            self.assertFalse(self.both_settings())
        for section, key, value in [
            ("source","host","0.0.0.0"),("analysis","database","fixture_source"),
            ("analysis","socket_dir","/tmp/../escape"),("analysis","socket_dir","/tmp/x;host=other"),
            ("ssh","remote_port",True),("ssh","host","-oUnsafe"),
            ("timeouts","connect_seconds",0),("timeouts","child_seconds",120.0),
            ("timeouts","statement_seconds",91),("ssh","agent_socket","relative"),
            ("source","user","role;password=sentinel"),
        ]:
            self.config=copy.deepcopy(original);self.config[section][key]=value
            self.assertFalse(self.both_settings())

    def test_duplicate_escaped_keys_and_no_fallback(self):
        for text in ('{"version":1,"vers\\u0069on":1}', '[]', '{"version":NaN}', '{}'):
            self.path.write_text(text)
            with self.assertRaises(SettingsError):
                load_settings(self.path, checkout_root=self.checkout)
            self.assertFalse(self.php(action="settings",path=str(self.path),checkout=str(self.checkout))["ok"])

    def test_file_mode_symlink_and_unknown_secret(self):
        self.path.chmod(0o644)
        with self.assertRaises(SettingsError):
            load_settings(self.path, checkout_root=self.checkout)
        self.assertFalse(self.php(action="settings",path=str(self.path),checkout=str(self.checkout))["ok"])
        self.save()
        link=self.base/"link";link.symlink_to(self.path)
        self.assertFalse(self.php(action="settings",path=str(link),checkout=str(self.checkout))["ok"])
        self.config["source"]["password"]="sentinel-not-a-real-secret"
        self.assertFalse(self.both_settings())

    def test_fixture_plan_parity_and_partial_details(self):
        for mode in ("same","insert","changed","extra","late","empty"):
            source=fixture();dest=copy.deepcopy(source)
            if mode=="insert":dest={k:[] for k in source}
            if mode=="changed":dest["race_result_detail"][0]["rank"]="2"
            if mode=="extra":source["race_payouts"]=[]
            if mode=="late":dest["race_result_detail"]=[]
            if mode=="empty":source=dest={k:[] for k in source}
            columns={k:list(v[0]) for k,v in fixture().items()}
            py=plan(DAY,source,dest)
            ph=self.php(action="plan",source=source,destination=dest,date=DAY,columns=columns)
            self.assertTrue(ph["ok"])
            self.assertEqual(ph["conflict"],py["requires_review"])
            for table in source:
                self.assertEqual(ph["counts"][table]["insert"],len(py["tables"][table]["insert"]))
                self.assertEqual(ph["counts"][table]["changed"],len(py["tables"][table]["changed"]))
                self.assertEqual(ph["counts"][table]["destination_only"],len(py["tables"][table]["destination_only"]))

    def test_invalid_race_data(self):
        for mode in ("orphan","date","duplicate","code"):
            source=fixture()
            if mode=="orphan":source["race_master"]=[]
            if mode=="date":source["race_master"][0]["race_date"]="2026-11-27"
            if mode=="duplicate":source["race_master"].append(copy.deepcopy(source["race_master"][0]))
            if mode=="code":source["race_master"][0]["race_code"]="wrong"
            with self.assertRaises(ValueError):plan(DAY,source,fixture())
            self.assertFalse(self.php(action="plan",source=source,destination=fixture(),date=DAY,columns={k:list(v[0]) for k,v in fixture().items()})["ok"])

    def test_dates_modes_and_ranges(self):
        today=date(2026,12,3)
        cases=[("2026-12-02",True,False,False,True),
               ("2026-12-03",True,False,True,True),
               ("2026-12-03",False,True,True,False),
               ("2026-12-04",True,False,True,False),
               ("2026-12-02",True,True,False,False)]
        for day,dry,apply,include,expected in cases:
            self.assertEqual(self.php(action="day",date=day,dry=dry,apply=apply,include_today=include,today=str(today))["ok"],expected)
        ranges.validate_range(date(2026,11,2),date(2026,12,2),today)
        for start,end in [(date(2026,11,1),date(2026,12,2)),(today,today)]:
            with self.assertRaises(ValueError):ranges.validate_range(start,end,today,apply=True)
        self.assertEqual(tuple(map(str,daily.bounds(today))),("2026-11-28","2026-12-02"))
        self.assertEqual(tuple(map(str,daily.bounds(today,True))),("2026-11-03","2026-12-02"))

    def prepare_snapshot(self):
        ranges.configure_runtime(str(self.path))
        daily.configure_runtime(str(self.path))
        paths=ranges.PATHS
        run=paths["snapshots"]/"prepare-fixture"
        run.mkdir(parents=True)
        paths["manifests"].mkdir()
        paths["state"].mkdir(mode=0o700)
        snap=dict(date=DAY,source=dict(db=self.config["source"]["database"],usr=self.config["source"]["user"],ro="on"),
                  destination_database=self.config["analysis"]["database"],tables=fixture(),columns={k:list(v[0]) for k,v in fixture().items()})
        path=run/"snapshot.json";path.write_text(json.dumps(snap));path.chmod(0o600)
        sha=hashlib.sha256(path.read_bytes()).hexdigest()
        return path,sha,paths

    def test_snapshot_hash_manifest_and_pending(self):
        path,sha,paths=self.prepare_snapshot()
        self.assertEqual(ranges.load_snapshot(path,sha,DAY)["tables"],fixture())
        args=dict(action="snapshot",config=str(self.path),checkout=str(self.checkout),path=str(path),sha256=sha,date=DAY,apply=True)
        self.assertTrue(self.php(**args)["ok"])
        with self.assertRaises(RuntimeError):ranges.load_snapshot(path,"0"*64,DAY)
        self.assertFalse(self.php(**{**args,"sha256":"0"*64})["ok"])
        manifest=paths["manifests"]/"plan.json"
        manifest.write_text(json.dumps(dict(format="dashboard-sync-range/v1",days={DAY:dict(snapshot=str(path),sha256=sha)})));manifest.chmod(0o600)
        a=dict(action="manifest",config=str(self.path),checkout=str(self.checkout),manifest=str(manifest),date=DAY,path=str(path),sha256=sha)
        self.assertTrue(self.php(**a)["ok"])
        self.assertFalse(self.php(**{**a,"sha256":"0"*64})["ok"])
        (paths["state"]/("commit-pending-"+DAY+".json")).write_text("{}")
        calls=[]
        with self.assertRaises(RuntimeError):ranges.prepare_approved(DAY,{},run=lambda *x:calls.append(x))
        self.assertEqual(calls,[])

    def test_command_config_manifest_propagation(self):
        ranges.configure_runtime(str(self.path))
        command=ranges.single_command(DAY,"dry-run")
        self.assertEqual(command[0],self.config["executables"]["php"])
        self.assertIn(str(self.path),command)
        with self.assertRaises(ValueError):ranges.single_command(DAY,"apply")
        manifest=self.base/"manifest.json";manifest.write_text("{}");manifest.chmod(0o600)
        c=ranges.single_command(DAY,"apply","snapshot","a"*64,str(manifest))
        self.assertEqual(c[-6:],["--snapshot","snapshot","--sha256","a"*64,"--manifest",str(manifest)])
        daily.configure_runtime(str(self.path))
        cmd=daily.range_command([DAY,"2026-11-29"],str(manifest))
        self.assertEqual(cmd[0],self.config["executables"]["python"])
        self.assertEqual(cmd[2:4],["--config",str(self.path)])
        self.assertEqual(cmd[-3:],["--apply","--manifest",str(manifest)])

    def test_state_only_in_temp_and_no_import_side_effect(self):
        state=self.base/"state";state.mkdir(mode=0o700)
        write_state(state,"status.json",dict(status="dry_run_pass"))
        self.assertEqual(json.loads((state/"status.json").read_text())["status"],"dry_run_pass")
        before=sorted(str(p) for p in self.base.rglob("*"))
        with patch.object(Path,"write_text",side_effect=AssertionError("write")),patch.object(Path,"mkdir",side_effect=AssertionError("mkdir")):
            importlib.reload(daily);importlib.reload(ranges)
        self.assertEqual(before,sorted(str(p) for p in self.base.rglob("*")))
        self.assertEqual(daily.classify(counts(source=0)),"empty_unconfirmed")
        self.assertEqual(daily.classify(counts(changed=1)),"review_required")
        self.assertEqual(daily.classify(counts(extra=1)),"review_required")

    def test_preflight_failure_stops_all_apply(self):
        calls=[]
        def prepare(day,item,run):
            if day=="2026-11-29":raise RuntimeError("fixture conflict")
            return {},False
        with patch.object(ranges,"prepare_approved",prepare):
            with self.assertRaises(RuntimeError):
                ranges.process([DAY,"2026-11-29"],"apply",dict(days={DAY:{},"2026-11-29":{}}),
                               run=lambda *x:calls.append(x),log=lambda *a,**k:None)
        self.assertEqual(calls,[])

    def test_range_approved_reference_and_failure_stops_later_days(self):
        days=[DAY,"2026-11-29","2026-11-30"]
        approved={"days":{day:{"snapshot":"approved-"+day,"sha256":"a"*64} for day in days}}
        seen=[]
        def prepare(day,item,run):
            return {"snapshot":"fresh-"+day,"sha256":"a"*64,"counts":{}},False
        def run(day,mode,*args):
            seen.append((day,mode,args))
            if day==days[1]:raise RuntimeError("fixture failure")
            return {"date":day,"status":"sync_success"}
        with patch.object(ranges,"prepare_approved",prepare),contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError):
                ranges.process(days,"apply",approved,run=run,log=lambda *a,**k:None)
        self.assertEqual([item[0] for item in seen],days[:2])
        self.assertEqual(seen[0][2],("approved-"+DAY,"a"*64))

    def test_already_equal_does_not_apply(self):
        with patch.object(ranges,"prepare_approved",return_value=({"counts":{}},True)),contextlib.redirect_stdout(io.StringIO()):
            result=ranges.process([DAY],"apply",{"days":{DAY:{}}},
                                  run=lambda *a: self.fail("must not apply"),log=lambda *a,**k:None)
        self.assertEqual(result[0]["status"],"already_synced")

    def test_provisional_and_identity_mismatch(self):
        path,sha,paths=self.prepare_snapshot()
        snap=json.loads(path.read_text())
        snap["provisional"]=True;path.write_text(json.dumps(snap));path.chmod(0o600)
        sha=hashlib.sha256(path.read_bytes()).hexdigest()
        with self.assertRaises(RuntimeError):ranges.load_snapshot(path,sha,DAY)
        args=dict(action="snapshot",config=str(self.path),checkout=str(self.checkout),path=str(path),sha256=sha,date=DAY,apply=True)
        self.assertFalse(self.php(**args)["ok"])
        snap.pop("provisional");snap["source"]["ro"]="off";path.write_text(json.dumps(snap));path.chmod(0o600)
        args["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertFalse(self.php(**args)["ok"])

    def test_runtime_interlock_blocks_untested_adapters(self):
        from dashboard_runtime import assert_live_profile
        with self.assertRaises(RuntimeError):assert_live_profile(self.config)
        self.assertFalse(self.php(action="profile",data=self.config)["ok"])
        allowed=copy.deepcopy(self.config)
        allowed["analysis"]["database"]="boatrace_analysis"
        allowed["source"]["database"]="devdb"
        allowed["source"]["user"]="boatrace_dashboard_ro"
        assert_live_profile(allowed)
        self.assertTrue(self.php(action="profile",data=allowed)["ok"])

        with self.assertRaises(RuntimeError):runtime_guard()
        self.assertFalse(self.php(action="guard")["ok"])
        ranges.configure_runtime(str(self.path))
        with self.assertRaises(RuntimeError):ranges.invoke(DAY,"dry-run")

if __name__=="__main__":unittest.main()
