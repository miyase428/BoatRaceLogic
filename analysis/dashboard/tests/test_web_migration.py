import json
from pathlib import Path
import subprocess
import unittest

class WebMigration(unittest.TestCase):
    def render(self,case="normal",request=None):
        blocked="proc_open,exec,shell_exec,system,passthru,popen,fsockopen,pfsockopen,stream_socket_client,stream_socket_server,socket_create,curl_init,dl"
        p=subprocess.run(["php","-n","-d","extension=posix","-d","disable_functions="+blocked,str(Path(__file__).with_name("php_web_fixture.php"))],
            input=json.dumps({"case":case,"request":request or {}}),capture_output=True,text=True,timeout=5)
        self.assertEqual(p.returncode,0,p.stderr);self.assertEqual(p.stderr,"")
        return p.stdout
    def test_24_venue_index(self):self.assertEqual(self.render().count('class="venue-index-card"'),24)
    def test_detail_and_six_tabs(self):
        html=self.render(request={"stadium":"01","tab":"course"})
        self.assertEqual(html.count('data-venue-tab data-tab-id='),6)
        self.assertEqual(html.count('data-course-select='),6)
        self.assertIn("25.00%",html);self.assertIn("95%信頼区間",html);self.assertIn("品質注意",html)
    def test_invalid_stadium_safe(self):
        html=self.render(request={"stadium":'<script>fixture</script>'})
        self.assertIn("場データを表示できません",html);self.assertNotIn("<script>fixture",html)
    def test_xss_escaped(self):
        html=self.render("xss",{"stadium":"01"})
        self.assertNotIn('<script>alert',html);self.assertIn('&lt;script&gt;',html)
    def test_missing_and_broken_safe(self):
        for case in ("missing","broken","missing-key","bad-rate"):
            html=self.render(case,{"stadium":"01"});self.assertIn("データ未接続",html);self.assertNotIn("実データ接続済み",html)
    def test_zero_not_coerced_to_zero_percent(self):
        html=self.render("zero",{"stadium":"01"})
        self.assertNotIn("0.00%",html);self.assertIn("95%信頼区間 —",html)
    def test_javascript_interactions_without_browser(self):
        script=Path(__file__).with_name("test_web_interactions.js")
        win="\\\\wsl.localhost\\Ubuntu-24.04"+str(script).replace("/","\\")
        p=subprocess.run(["/mnt/c/Program Files/nodejs/node.exe",win],capture_output=True,text=True,timeout=10)
        self.assertEqual(p.returncode,0,p.stderr);self.assertIn("PASS",p.stdout)
