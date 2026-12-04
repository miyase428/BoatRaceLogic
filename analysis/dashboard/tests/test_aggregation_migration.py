import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

class AggregateMigration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="dashboard-aggregate-");self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);(self.root/"runtime").mkdir(mode=0o700);(self.root/"runtime/output").mkdir(mode=0o700)
        self.repo=Path(__file__).resolve().parents[3]
        data=json.loads((self.repo/"config/dashboard_settings.example.json").read_text())
        data["runtime_root"]=str(self.root/"runtime")
        self.config=self.root/"config.json";self.config.write_text(json.dumps(data));self.config.chmod(0o600)
    def run_case(self,case="normal",all=False):
        blocked="proc_open,exec,shell_exec,system,passthru,popen,fsockopen,pfsockopen,stream_socket_client,stream_socket_server,socket_create,curl_init,dl"
        return subprocess.run(["php","-n","-d","extension=posix","-d","disable_functions="+blocked,str(Path(__file__).with_name("php_aggregation_fixture.php"))],
          input=json.dumps({"config":str(self.config),"case":case,"all":all}),capture_output=True,text=True,timeout=5)
    def test_kry_contract_and_wilson(self):
        p=self.run_case();self.assertEqual(p.returncode,0,p.stderr)
        data=json.loads(p.stdout);self.assertEqual(data["validated"],{"venues":1,"courses":6});self.assertTrue(data["trial"])
        venue=data["first_venue"];self.assertEqual(venue["quality"]["valid_race_rate"],.5)
        self.assertFalse(venue["courses"][0]["reference_value"])
        ci=venue["courses"][0]["first"]["ci95"]
        z=1.959963984540054
        self.assertAlmostEqual(ci["lower"],1/(1+z*z/200),places=12);self.assertAlmostEqual(ci["upper"],1,places=12)
    def test_all_24_contract(self):
        p=self.run_case(all=True);self.assertEqual(p.returncode,0,p.stderr)
        data=json.loads(p.stdout);self.assertEqual(data["validated"],{"venues":24,"courses":144});self.assertFalse(data["trial"])
    def test_zero_values_are_null_reference(self):
        p=self.run_case("zero");self.assertEqual(p.returncode,0,p.stderr)
        c=json.loads(p.stdout)["first_venue"]["courses"][0]
        self.assertTrue(c["reference_value"]);self.assertIsNone(c["first"]["rate"]);self.assertIsNone(c["first"]["ci95"])
    def test_null_count_rejected(self):self.assertNotEqual(self.run_case("null-count").returncode,0)
    def test_missing_course_rejected(self):self.assertNotEqual(self.run_case("missing-course").returncode,0)
    def test_wrong_database_rejected(self):self.assertNotEqual(self.run_case("wrong-db").returncode,0)
    def test_required_key_rejected(self):self.assertNotEqual(self.run_case("missing-key").returncode,0)
    def test_null_rate_rejected(self):self.assertNotEqual(self.run_case("null-rate").returncode,0)
    def test_sha_mismatch_rejected(self):self.assertNotEqual(self.run_case("bad-sha").returncode,0)

    def test_sha_list_missing_rejected(self):self.assertNotEqual(self.run_case("missing-sha").returncode,0)

    def test_wrong_user_rejected(self):self.assertNotEqual(self.run_case("wrong-user").returncode,0)
    def test_tcp_destination_rejected(self):self.assertNotEqual(self.run_case("wrong-host").returncode,0)
    def test_readwrite_aggregation_rejected(self):self.assertNotEqual(self.run_case("read-write").returncode,0)
