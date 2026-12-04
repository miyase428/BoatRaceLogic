import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dashboard_transition_check import observe
from dashboard_files import atomic_json,entry_lock

class IdentitySafety(unittest.TestCase):
    def run_case(self,**data):
        blocked="proc_open,exec,shell_exec,system,passthru,popen,fsockopen,pfsockopen,stream_socket_client,stream_socket_server,socket_create,curl_init,dl"
        p=subprocess.run(["php","-n","-d","extension=posix","-d","disable_functions="+blocked,str(Path(__file__).with_name("php_identity_fixture.php"))],input=json.dumps(data),capture_output=True,text=True,timeout=5)
        self.assertEqual(p.returncode,0,p.stderr);return json.loads(p.stdout)
    def test_readonly_match(self):self.assertTrue(self.run_case()["accepted"])
    def test_readwrite_match(self):self.assertTrue(self.run_case(readonly=False)["accepted"])
    def reject(self,**data):
        out=self.run_case(**data);self.assertFalse(out["accepted"]);self.assertEqual(out["insert_calls"],0);self.assertEqual(out["commit_calls"],0)
    def test_wrong_db(self):self.reject(override={"db":"devdb"})
    def test_wrong_user(self):self.reject(override={"usr":"other"})
    def test_tcp(self):self.reject(override={"addr":"127.0.0.1"})
    def test_readwrite_when_readonly(self):self.reject(override={"ro":"off"})
    def test_readonly_when_apply(self):self.reject(readonly=False,override={"ro":"on"})
    def test_relative_socket(self):self.reject(socket="localhost")

class TransitionSafety(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="dashboard-transition-");self.addCleanup(self.tmp.cleanup);self.base=Path(self.tmp.name)
        self.old=self.base/"legacy";self.audit=self.old/"output/sync-trial";self.audit.mkdir(parents=True,mode=0o700)
        (self.audit/"daily-state").mkdir()
        for n in ("dashboard-sync.lock","dashboard-sync-range.lock","daily-state/daily.lock"):(self.audit/n).touch(mode=0o600)
        self.runtime=self.base/"runtime";self.runtime.mkdir(mode=0o700)
        for n in ("state","locks"):(self.runtime/n).mkdir(mode=0o700)
    def check(self):return observe(self.old,self.runtime)
    def test_empty_is_not_activation(self):self.assertFalse(self.check()["safe_to_activate"]);self.assertEqual(self.check()["issues"],[])
    def test_legacy_pending_blocks(self):atomic_json(self.audit,"commit-pending-day.json",{});self.assertIn("legacy_unresolved_record",self.check()["issues"])
    def test_new_attempt_blocks(self):atomic_json(self.runtime/"state","attempt-2020-01-01.json",{});self.assertIn("new_unresolved_or_invalid_state",self.check()["issues"])
    def test_legacy_busy(self):
        with (self.audit/"dashboard-sync.lock").open("rb") as f:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);self.assertIn("legacy_writer_lock_held",self.check()["issues"])
    def test_lock_no_create(self):
        (self.audit/"dashboard-sync.lock").unlink();self.assertIn("legacy_lock_missing_or_unsafe",self.check()["issues"]);self.assertFalse((self.audit/"dashboard-sync.lock").exists())
    def test_legacy_success_not_imported(self):atomic_json(self.audit,"commit-verified-old.json",{"status":"success"});self.assertFalse(self.check()["legacy_success_imported"]);self.assertEqual(list((self.runtime/"state").iterdir()),[])
    def test_new_lock_busy(self):
        with entry_lock(self.runtime/"locks","single"):self.assertIn("new_lock_busy_or_invalid",self.check()["issues"])
    def test_new_lock_replaced(self):
        with entry_lock(self.runtime/"locks","single"):pass
        (self.runtime/"locks/single").rename(self.runtime/"locks/moved");(self.runtime/"locks/single").mkdir(mode=0o700)
        self.assertIn("new_lock_busy_or_invalid",self.check()["issues"])
