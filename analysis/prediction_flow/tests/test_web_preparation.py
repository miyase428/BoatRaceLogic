import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from analysis.prediction_flow.tests import test_contracts as fixture_module
from analysis.prediction_flow.presentation import view,render,STATES
from analysis.prediction_flow.research_signals import compare_frozen_signal,compare_frozen_attack_success,CORES
from analysis.prediction_flow.web_runtime import php,calculate_web
from analysis.prerace.term_contract import TermError,digest

class WebPreparation(unittest.TestCase):
 def setUp(self):
  self.fixture=fixture_module.FlowContracts('test_exhibition_valid');self.fixture.setUp();self.p=self.fixture.packet(self.fixture.ex)
 def tearDown(self):self.fixture.tearDown()
 def show(self,state='post_ready',**kw):
  return view(self.p,state=state,now=kw.get('now','2026-12-05T08:00:03+09:00'),current_generation=kw.get('generation',self.p['b_generation']))
 def test_nine_states(self):
  for state in set(STATES)-{'pre_ready'}:
   v=self.show(state);self.assertFalse(v['formal_eligible']);self.assertTrue(v['comparison_only'])
 def test_ready_phase_denied(self):
  with self.assertRaises(TermError):self.show('pre_ready')
 def test_generation_update_overrides_ready(self):self.assertEqual(self.show(generation='0'*64)['state'],'generation_changed')
 def test_staleness_overrides_ready(self):self.assertEqual(self.show(now='2026-12-05T08:16:02+09:00')['state'],'stale')
 def test_deadline_overrides_ready(self):self.assertEqual(self.show(now=self.p['deadline_at'])['state'],'postdeadline_reference')
 def test_clock_before_execution_rejected(self):
  with self.assertRaises(TermError):self.show(now='2026-12-05T08:00:01+09:00')
 def test_formal_packet_rejected(self):
  self.p['formal_eligible']=True
  with self.assertRaises(TermError):self.show()
 def test_html_escaped(self):
  self.p['hold_reasons'].append('<script>alert(1)</script>')
  text=render([self.show('model_held')]);self.assertNotIn('<script>alert',text);self.assertIn('&lt;script&gt;',text)
 def test_connection_policy(self):
  text=render([self.show()]);self.assertIn("connect-src \'none\'",text);self.assertIn('比較専用・正式利用不可',text)
  self.assertNotIn('serviceWorker.register',text);self.assertNotIn('fetch(',text)
 def test_readiness_not_confirmation(self):
  text=render([self.show()]);self.assertIn('正式利用不可',text);self.assertIn('保留理由',text)
 def test_no_endpoint_override(self):
  with self.assertRaises(TermError):php({'endpoint':'sum_api.php','params':{}})
 def test_source_identity_required(self):
  with self.assertRaises(TermError):php({'endpoint':'tenji_api.php','params':{},'source_sha256':'0'*64})
 def test_real_db_mode_blocked(self):
  class DB:cfg={'mode':'analysis-readonly'}
  with self.assertRaises(TermError):calculate_web(DB(),self.fixture.b,self.fixture.ex,{})
 def test_signal_absence_explicit_hold(self):
  for name in CORES:
   d=compare_frozen_signal(name,None,b=self.fixture.b,ex=self.fixture.ex)
   self.assertEqual(d['status'],'BLOCKED');self.assertFalse(d['activation_allowed'])
 def test_signal_unknown_rejected(self):
  with self.assertRaises(TermError):compare_frozen_signal('UNKNOWN',None,b=self.fixture.b,ex=self.fixture.ex)
 def test_attack_success_missing_upstream(self):
  d=compare_frozen_attack_success(None,None,b=self.fixture.b,ex=self.fixture.ex);self.assertEqual(d['status'],'BLOCKED');self.assertFalse(d['activation_allowed'])
 def test_signal_bad_schema(self):
  with self.assertRaises(TermError):compare_frozen_signal('WALL_R',{},b=self.fixture.b,ex=self.fixture.ex)
 def test_signal_generation_rejected(self):
  s={'format':'boatrace-canonical-signal-replay/v1','signal':'WALL_R','b_generation':'0'*64,'exhibition_generation':digest(self.fixture.ex),'as_of':self.fixture.ex['as_of'],'provider':{},'provider_sha256':digest({}),'training_term_policy':'UNKNOWN'}
  with self.assertRaises(TermError):compare_frozen_signal('WALL_R',s,b=self.fixture.b,ex=self.fixture.ex)
if __name__=='__main__':unittest.main()
