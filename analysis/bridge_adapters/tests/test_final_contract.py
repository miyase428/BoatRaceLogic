"""Actual pinned producer/link/endpoint/receiver; no operational connection."""
import copy,base64,unittest,json
from pathlib import Path
from datetime import timedelta
from . import test_bridge as previous
from .final_contract_fixture import UbuntuEndpointFixture
from analysis.bridge_adapters.evidence import SideEvidence
from analysis.bridge_adapters.delivery import LatestDelivery,ReturnDelivery,verify_readiness_pair
from analysis.prerace.tests.input_fixtures import package
from analysis.prerace.term_contract import canonical,digest,TermError

def wire(path):
 return {'payload':base64.b64encode(path.read_bytes()).decode(),'signature':base64.b64encode(Path(str(path)+'.sig').read_bytes()).decode()}

class FinalContract(unittest.TestCase):
 setUpClass=classmethod(previous.BridgeIntegration.setUpClass.__func__)
 tearDown=previous.BridgeIntegration.tearDown
 new_channel=previous.BridgeIntegration.new_channel
 result=previous.BridgeIntegration.result
 new_channel_existing=previous.BridgeIntegration.new_channel_existing
 def setUp(self):
  previous.BridgeIntegration.setUp(self)
  self.peer.__exit__(None,None,None)
  self.peer=UbuntuEndpointFixture(self.root,signer=self.signer,clock=self.clock,streams=self.streams,receiver=self.receiver);self.peer.__enter__()
  _,self.ex=previous.BridgeIntegration.setup_three_streams(self)
  self.history=package(self.assets,target='2026-12-07',kind='history_b',asof=self.now)
  self.history['source_snapshot_id']='ARTIFICIAL-history-independent'
  self.hp=self.root/'history.json';self.hp.write_bytes(canonical(self.history))
  self.historical_results={'format':'boatrace-historical-results-evidence/v1','attempt_id':'daily-attempt-1','target_day':'2026-12-08','source_snapshot_id':'ARTIFICIAL-A-independent','scope':self.history['scope'],'tables':{name:{'row_count':index,'rows_sha256':str(index)*64}for index,name in enumerate(('race_master','race_result_detail','race_payouts'),1)}}
  self.ap=self.root/'historical-a.json';self.ap.write_bytes(canonical(self.historical_results))
  from step7_bridge.acquisition import build_acquisition_link,sign_acquisition_link
  completion=self.root/'completion.json'
  self.link=build_acquisition_link(attempt_id='daily-attempt-1',target_day='2026-12-08',sequence=1,historical_completion_path=completion,historical_signature_path=self.root/'completion-proof.json.sig',historical_results_path=self.ap,history_package_path=self.hp,b_package_path=self.root/'current.json',allowed_signers=self.signer.allowed,allowed_signers_sha256=self.signer.trust['allowed_signers_sha256'],identity=self.signer.trust['identity'],term_asset_root=self.assets,created_at=self.now)
  self.lp=self.root/'link.json';self.lp.write_bytes(canonical(self.link));sign_acquisition_link(self.lp,signing_key=self.signer.key)
  self.streams['prediction']['side_evidence']={'link':wire(self.lp),'historical_results':base64.b64encode(canonical(self.historical_results)).decode(),'history_package':base64.b64encode(canonical(self.history)).decode()}
  self.ep=self.root/'ex.json';self.ep.write_bytes(canonical(self.ex))
  from step7_bridge.readiness import publish_exhibition_ready
  orig=self.exproducer.publish;self.exproducer.publish=lambda **kw:orig(**kw,issued_at=self.now)
  self.er=publish_exhibition_ready(self.exproducer,package_path=self.ep,b_package_path=self.root/'current.json',term_asset_root=self.assets,finished_at=self.now,correction_generation=0,evidence_root=self.root/'ready')
  self.streams['exhibition']['side_evidence']={'ready':wire(Path(self.er['evidence_path'])),'delivery':wire(Path(self.er['delivery_path']))}
  trust={**self.signer.trust,'max_age_seconds':300}
  self.side=SideEvidence(self.root/'side',trust=trust,clock=self.clock)
  self.latest=LatestDelivery(self.channel,trust_by_stream={x:self.signer.trust for x in self.streams},root=self.root/'final-delivery',clock=self.clock,side_evidence=self.side)
 def check(self):
  n=self.latest.refresh(self.journal);self.latest.verify_pair(n,self.b,self.ex);return n
 def resign(self,x,name='bad-link'):
  sig=self.signer.sign(x,name,namespace='boatrace-acquisition-link')
  self.streams['prediction']['side_evidence']['link']=wire(Path(str(sig)[:-4]))
 def test_independent_ab_and_legacy_gate(self):
  n=self.check()
  self.assertNotEqual(self.history['source_snapshot_id'],self.b['source_snapshot_id'])
  self.assertNotEqual(self.historical_results['source_snapshot_id'],self.history['source_snapshot_id'])
  with self.assertRaises(TermError):verify_readiness_pair(n,self.b)
  out=ReturnDelivery(self.channel,self.root/'final-outbox');p=self.result()
  self.assertEqual(out.receive(p)['status'],'accepted');self.assertEqual(out.get(digest(p)),p)
 def test_other_attempt_content_rejected(self):
  x=copy.deepcopy(self.link);x['current_b']['event_id']='a'*32;self.resign(x)
  with self.assertRaisesRegex(TermError,'LINK_PREDICTION_BINDING'):self.check()
 def test_history_package_mixed_rejected(self):
  x=copy.deepcopy(self.history);x['source_snapshot_id']='different-attempt'
  self.streams['prediction']['side_evidence']['history_package']=base64.b64encode(canonical(x)).decode()
  with self.assertRaisesRegex(TermError,'LINK_HISTORY_B_BINDING'):self.check()
 def test_historical_a_cannot_be_replaced_by_history_b(self):
  self.streams['prediction']['side_evidence']['historical_results']=base64.b64encode(canonical(self.history)).decode()
  with self.assertRaisesRegex(TermError,'LINK_HISTORICAL_A_ATTEMPT'):self.check()
 def test_mixed_acquisition_attempt_rejected(self):
  value=copy.deepcopy(self.historical_results);value['attempt_id']='another-attempt'
  self.streams['prediction']['side_evidence']['historical_results']=base64.b64encode(canonical(value)).decode()
  with self.assertRaisesRegex(TermError,'LINK_HISTORICAL_A_ATTEMPT'):self.check()
 def test_v2_path_has_no_implicit_v1_fallback(self):
  value={**self.link,'format':'boatrace-daily-acquisition-link/v1'};self.resign(value)
  with self.assertRaisesRegex(TermError,'LINK_V2_REQUIRED'):self.check()
 def test_link_signature_namespace(self):
  sig=self.signer.sign(self.link,'wrong-ns',namespace='boatrace-acquisition-state')
  self.streams['prediction']['side_evidence']['link']=wire(Path(str(sig)[:-4]))
  with self.assertRaisesRegex(TermError,'SIGNATURE_MISMATCH'):self.check()
 def test_latest_link_failure_persists(self):
  from step7_bridge.acquisition import failed_acquisition_link
  self.check();x=failed_acquisition_link(attempt_id='daily-failed',target_day='2026-12-08',sequence=2,created_at=self.now,reason='ARTIFICIAL_FAILURE');self.resign(x)
  with self.assertRaisesRegex(TermError,'LINK_LATEST_FAILED'):self.check()
  self.resign(self.link,'old-link')
  with self.assertRaisesRegex(TermError,'SIDE_OLD_GENERATION'):self.check()
 def test_latest_notification_failure(self):
  self.check()
  self.producer.publish(state='failed',scope=self.b['scope'],source_snapshot_id=self.b['source_snapshot_id'],package_sha256=digest(self.b),event_id='f'*32,finished_at=self.now)
  with self.assertRaises(TermError):self.check()
  self.assertEqual(self.latest.packages,{})
 def test_stale_link(self):
  x={**self.link,'created_at':(self.now-timedelta(seconds=301)).isoformat()};self.resign(x)
  with self.assertRaisesRegex(TermError,'LINK_STALE'):self.check()
 def test_wrong_target(self):
  x={**self.link,'target_day':'2026-12-09'};self.resign(x)
  with self.assertRaisesRegex(TermError,'LINK_TARGET_DAY'):self.check()
 def test_sequence_reuse(self):
  self.check();x={**self.link,'attempt_id':'different-attempt'};self.resign(x)
  with self.assertRaisesRegex(TermError,'SIDE_SEQUENCE_REUSED'):self.check()
 def test_history_hash_tamper(self):
  x=copy.deepcopy(self.link);x['history_b']['package_sha256']='f'*64;self.resign(x)
  with self.assertRaisesRegex(TermError,'LINK_HISTORY_B_BINDING'):self.check()
 def test_historical_a_package_tamper(self):
  value=copy.deepcopy(self.historical_results);value['tables']['race_master']['row_count']+=1
  self.streams['prediction']['side_evidence']['historical_results']=base64.b64encode(canonical(value)).decode()
  with self.assertRaisesRegex(TermError,'LINK_HISTORICAL_A_BINDING'):self.check()
 def test_historical_a_malformed_table_hash_rejected(self):
  value=copy.deepcopy(self.historical_results);value['tables']['race_master']['rows_sha256']='invalid'
  self.streams['prediction']['side_evidence']['historical_results']=base64.b64encode(canonical(value)).decode()
  with self.assertRaisesRegex(TermError,'LINK_HISTORICAL_A_CONTENT'):self.check()
 def test_ex_ready_wrong_b(self):
  x={**self.er['evidence'],'b_generation':'0'*64}
  sig=self.signer.sign(x,'bad-ex',namespace='boatrace-exhibition-ready')
  self.streams['exhibition']['side_evidence']['ready']=wire(Path(str(sig)[:-4]))
  with self.assertRaisesRegex(TermError,'EX_READY_BINDING'):self.check()
 def test_ex_correction_and_old_rejection(self):
  self.check();old=copy.deepcopy(self.streams['exhibition']['side_evidence'])
  from step7_bridge.readiness import publish_exhibition_ready
  value=publish_exhibition_ready(self.exproducer,package_path=self.ep,b_package_path=self.root/'current.json',term_asset_root=self.assets,finished_at=self.now,correction_generation=1,evidence_root=self.root/'ready')
  self.streams['exhibition']['side_evidence']={'ready':wire(Path(value['evidence_path'])),'delivery':wire(Path(value['delivery_path']))};self.check()
  self.streams['exhibition']['side_evidence']=old
  with self.assertRaisesRegex(TermError,'EX_DELIVERY_BINDING'):self.check()
 def test_exhibition_delivery_mixed_generation(self):
  value=copy.deepcopy(self.er['delivery']);value['b_generation']='0'*64
  signature=self.signer.sign(value,'bad-delivery',namespace='boatrace-exhibition-ready-delivery')
  self.streams['exhibition']['side_evidence']['delivery']=wire(Path(str(signature)[:-4]))
  with self.assertRaisesRegex(TermError,'EX_DELIVERY_BINDING'):self.check()
 def test_exhibition_delivery_notice_hash_binding(self):
  value=copy.deepcopy(self.er['delivery']);value['notice_index_sha256']='0'*64
  signature=self.signer.sign(value,'bad-delivery-notice',namespace='boatrace-exhibition-ready-delivery')
  self.streams['exhibition']['side_evidence']['delivery']=wire(Path(str(signature)[:-4]))
  with self.assertRaisesRegex(TermError,'EX_DELIVERY_BINDING'):self.check()
 def test_exhibition_delivery_signature(self):
  self.streams['exhibition']['side_evidence']['delivery']['signature']=base64.b64encode(b'bad').decode()
  with self.assertRaisesRegex(TermError,'SIGNATURE_MISMATCH'):self.check()
 def test_receipt_query_after_ack_loss(self):
  self.check();p=self.result();out=ReturnDelivery(self.channel,self.root/'final-outbox');self.peer.drop='after_receive'
  with self.assertRaises(TermError):out.receive(p)
  restarted=ReturnDelivery(self.new_channel_existing(),out.store.root);proof=restarted.reconcile(digest(p))
  self.assertTrue(proof['object_verified']);self.assertEqual(restarted.receive(p)['status'],'duplicate')
  self.assertEqual(len(list(self.receiver.store.root.joinpath('receipts').glob('*.json'))),1)
 def test_missing_side_evidence_rejects(self):
  del self.streams['prediction']['side_evidence']
  with self.assertRaisesRegex(TermError,'DELIVERY_STREAM_BINDING'):self.check()
 def test_ex_ready_wrong_signature(self):
  self.streams['exhibition']['side_evidence']['ready']['signature']=base64.b64encode(b'bad').decode()
  with self.assertRaisesRegex(TermError,'SIGNATURE_MISMATCH'):self.check()
 def test_ex_deadline_expired(self):
  self.check();self.now=__import__('datetime').datetime.fromisoformat(self.ex['deadline_at'])
  with self.assertRaises(TermError):self.check()

class LateFailurePropagation(unittest.TestCase):
 def test_signed_failure_inside_worker_is_not_hidden_as_partial(self):
  import tempfile,threading
  from types import SimpleNamespace
  from analysis.prediction_flow.orchestrator import Orchestrator
  with tempfile.TemporaryDirectory(prefix='bridge-fixture-')as td:
   flow=object.__new__(Orchestrator);flow.root=Path(td);flow.workers=1
   for name in ('jobs','attempts'):(flow.root/name).mkdir()
   flow.pair=lambda *a,**kw:None
   flow.clock=lambda:__import__('datetime').datetime.fromisoformat('2026-12-08T08:00:00+09:00')
   def fail(_):raise TermError('LINK_LATEST_FAILED')
   flow.runner=SimpleNamespace(run=fail)
   with self.assertRaisesRegex(TermError,'LINK_LATEST_FAILED'):
    flow._jobs([{'kind':'basic','place':'KRY','race_codes':[]}],{},None,{})
   records=list((flow.root/'jobs').glob('*.json'))
   self.assertEqual(len(records),1);self.assertEqual(json.loads(records[0].read_text())['status'],'held')
