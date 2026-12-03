"""Additional safety tests. All effects stay in artificial private fixtures."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent));sys.path.insert(0,str(HERE.parents[1]))
from dashboard_files import secure_read, atomic_json, entry_lock
from dashboard_runtime import assert_clear
from dashboard_process import run_owned
import test_fault_injection as faults

class RevisionSafety(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="dashboard-revision-");self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)

    def tx(self,scenario):
        for name in ("logs","state"):(self.root/name).mkdir(mode=0o700,exist_ok=True)
        p=subprocess.run(faults.PHP,input=json.dumps({"root":str(self.root),"scenario":scenario}),capture_output=True,text=True,timeout=5)
        metrics=[json.loads(line) for line in p.stdout.splitlines() if line.startswith("{")][-1]
        return p.returncode,metrics

    def test_start_storage_failure_never_connects(self):
        code,m=self.tx("start_storage_fail")
        self.assertNotEqual(code,0);self.assertEqual(m["inserts"],0);self.assertEqual(m["commits"],0)

    def test_failure_after_receipt_publish_blocks_restart(self):
        code,m=self.tx("receipt_after_publish_fail")
        self.assertNotEqual(code,0);self.assertEqual(m["persisted_rows"],3)
        self.assertTrue(m["restart_blocked"]);self.assertNotIn("sync_success",m["events"])
        with self.assertRaises(RuntimeError):assert_clear({"state":self.root/"state"})

    def test_unknown_commit_blocks_all_entries_on_restart(self):
        code,m=self.tx("commit_response_lost")
        self.assertTrue(m["restart_blocked"])
        with self.assertRaises(RuntimeError):assert_clear({"state":self.root/"state"})
        self.assertEqual(m["persisted_rows"],3)

    def test_completed_receipt_is_validated_not_just_log(self):
        code,m=self.tx("normal")
        self.assertEqual(code,0);self.assertFalse(m["restart_blocked"])
        receipt=next((self.root/"state").glob("receipt-*.json"));receipt.write_text("{")
        with self.assertRaises(ValueError):assert_clear({"state":self.root/"state"})

    def test_orphan_receipt_rejected(self):
        atomic_json(self.root,"receipt-fixture.json",{"date":"2026-11-28"})
        with self.assertRaises(RuntimeError):assert_clear({"state":self.root})

    def test_incomplete_temp_rejected_on_restart(self):
        (self.root/".status.json.interrupted").write_text("{")
        with self.assertRaises(RuntimeError):assert_clear({"state":self.root})

    def test_content_mutation_during_fd_read_rejected(self):
        p=self.root/"config.json";p.write_text('{"version":1}');p.chmod(0o600)
        original=os.read;armed=True
        def mutate(fd,size):
            nonlocal armed
            if armed:armed=False;p.write_text('{"version":2}')
            return original(fd,size)
        with patch("dashboard_files.os.read",mutate):
            with self.assertRaises(ValueError):secure_read(p,private=True)
        self.assertFalse(armed)

    def test_lock_directory_rename_detected(self):
        with entry_lock(self.root,"single") as check:
            (self.root/"single").rename(self.root/"changed")
            with self.assertRaises(ValueError):check()

    def test_layered_lock_ownership_and_peer_exclusion(self):
        with entry_lock(self.root,"daily"),entry_lock(self.root,"range"),entry_lock(self.root,"single"):
            for kind in ("daily","range","single"):
                with self.assertRaises(BlockingIOError):
                    with entry_lock(self.root,kind):pass

    def test_failed_serialization_no_published_manifest(self):
        with self.assertRaises(TypeError):atomic_json(self.root,"plan.json",{"invalid":object()})
        self.assertFalse((self.root/"plan.json").exists());self.assertFalse(list(self.root.glob(".*")))

    def test_child_cleanup_precedes_lock_release(self):
        pidfile=self.root/"pids.json"
        with entry_lock(self.root,"single"):
            with self.assertRaises(RuntimeError):
                run_owned([sys.executable,"-B",str(HERE/"process_fixture.py"),"detached",str(pidfile)],.3)
            meta=json.loads(pidfile.read_text())
            self.assertFalse(Path("/proc",str(meta["root"])).exists())
            self.assertFalse(Path("/proc",str(meta["child"])).exists())
        with entry_lock(self.root,"single"):pass

    def test_php_duplex_pipes(self):
        blocked=faults.BLOCKED.replace("proc_open,","")
        p=subprocess.run(["/usr/bin/php","-n","-d","extension=posix","-d","disable_functions="+blocked,
                          str(HERE/"php_process_fixture.php")],
                         input=json.dumps({"mode":"duplex","pidfile":str(self.root/"pids")}),
                         capture_output=True,text=True,timeout=8)
        self.assertEqual(p.returncode,0,p.stderr)
        result=json.loads(p.stdout)
        self.assertEqual(result,{"code":0,"out_bytes":1048576,"err_bytes":1048576})

    def test_php_timeout_owns_artificial_tree(self):
        blocked=faults.BLOCKED.replace("proc_open,","")
        pidfile=self.root/"pids"
        p=subprocess.run(["/usr/bin/php","-n","-d","extension=posix","-d","disable_functions="+blocked,
                          str(HERE/"php_process_fixture.php")],
                         input=json.dumps({"mode":"detached","pidfile":str(pidfile)}),
                         capture_output=True,text=True,timeout=8)
        self.assertEqual(p.returncode,0,p.stderr);self.assertEqual(json.loads(p.stdout)["code"],124)
        meta=json.loads(pidfile.read_text())
        self.assertFalse(Path("/proc",str(meta["root"])).exists());self.assertFalse(Path("/proc",str(meta["child"])).exists())
        observed=subprocess.run([sys.executable,"-B",str(HERE/"process_observer.py"),"php-parent-term"],capture_output=True,text=True,timeout=12)
        self.assertEqual(observed.returncode,0,observed.stderr)
        result=json.loads(observed.stdout)
        self.assertFalse(result["surviving_fixture_child"]);self.assertTrue(result["cleanup"])


    def test_real_parent_sigterm_cleanup(self):
        p=subprocess.run([sys.executable,"-B",str(HERE/"process_observer.py"),"parent-term"],capture_output=True,text=True,timeout=12)
        self.assertEqual(p.returncode,0,p.stderr)
        data=json.loads(p.stdout)
        self.assertFalse(data["surviving_fixture_child"]);self.assertTrue(data["cleanup"])

    def test_real_parent_sigint_cleanup(self):
        p=subprocess.run([sys.executable,"-B",str(HERE/"process_observer.py"),"parent-int"],capture_output=True,text=True,timeout=12)
        self.assertEqual(p.returncode,0,p.stderr)
        data=json.loads(p.stdout)
        self.assertFalse(data["surviving_fixture_child"]);self.assertTrue(data["cleanup"])
