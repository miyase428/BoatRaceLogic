"""One shared entry for preparation only. No operational apply mode exists."""
import argparse,json,sys,os,stat
from pathlib import Path
from datetime import datetime
from analysis.prerace.term_contract import read_json,digest,TermError,JST,instant
from analysis.prerace.generation_store import write_new,private
from analysis.prediction_flow.orchestrator import Orchestrator,FixtureLatest
from analysis.prediction_flow.results import MockUbuntu,encoded
from analysis.prediction_flow.exhibition import ExhibitionStore
from analysis.prediction_flow.historical import audit_day

class FileFixtureLatest(FixtureLatest):
 def __init__(self,spec,clock):super().__init__({},clock);self.spec=spec
 def refresh(self,journal):
  self.packets={role:{'index':read_json(value['index']),'event':read_json(value['event']),'index_signature':value['index_signature'],'event_signature':value['event_signature'],'trust':read_json(value['trust']),'index_bytes':Path(value['index']).read_bytes(),'event_bytes':Path(value['event']).read_bytes()}for role,value in self.spec.items()}
  return super().refresh(journal)

def main():
 p=argparse.ArgumentParser();p.add_argument('--preparation-only',action='store_true',required=True);p.add_argument('--fixture-plan');p.add_argument('--fixture-now');p.add_argument('--mode',choices=['morning','daytime','status'],default='status');p.add_argument('--root');a=p.parse_args()
 try:
  if a.mode=='status':
   root=private(a.root);records=[read_json(x)for x in(root/'jobs').glob('*.json')];print(json.dumps({'jobs':len(records),'completed':sum(x['status']=='completed'for x in records),'held':sum(x['status']=='held'for x in records),'pending':sum(not(root/'jobs'/x.name).exists()for x in(root/'attempts').glob('*.json')),'formal_eligible':False}));return 0
  plan_path=Path(a.fixture_plan);metadata=plan_path.stat()
  if plan_path.is_symlink()or metadata.st_uid!=os.getuid()or stat.S_IMODE(metadata.st_mode)!=0o600:raise TermError('PRIVATE_FIXTURE_PLAN_REQUIRED')
  plan=read_json(plan_path)
  if plan.get('format')!='boatrace-prediction-flow-fixture/v1':raise TermError('FIXTURE_PLAN_FORMAT')
  clock=(lambda:instant(a.fixture_now))if a.fixture_now else(lambda:datetime.now(JST));b=read_json(plan['input_package']);latest=FileFixtureLatest(plan['latest_streams'],clock);receiver=MockUbuntu(plan['mock_ubuntu_root']);flow=Orchestrator(root=plan['flow_root'],db_config=plan['db_config'],input_store=plan['input_store'],assets=plan['assets'],runtime_settings=plan['runtime_settings'],latest=latest,receiver=receiver,clock=clock,workers=plan['workers'],memory_budget_mib=plan['worker_memory_budget_mib'],history_generations=plan.get('history_generations',[]))
  if a.mode=='morning':
   historical=read_json(plan['historical_package']);audit=lambda db:{**audit_day(db,historical['scope']['to'],historical['tables']),'source_package_sha256':digest(historical),'event_id':historical['event_id'],'source_snapshot_id':historical['source_snapshot_id']};result=flow.morning(b,historical_audit=audit,term_mode=plan['term_mode'])
  else:
   ex=read_json(plan['exhibition_package']);verified=latest.refresh(flow.journal)['exhibition'];result=flow.daytime(b,ex,exhibition_store=ExhibitionStore(plan['exhibition_store']),verified_notice=verified,term_mode=plan['term_mode'])
  payload=encoded(result);target=flow.root/'summaries'/(digest(payload)+'.json')
  if not target.exists():write_new(target,payload)
  print(json.dumps(payload));return 0 if result['status']=='comparison_complete'else 2
 except Exception as e:print(json.dumps({'status':'held','reason':str(e)if isinstance(e,TermError)else type(e).__name__,'formal_eligible':False}),file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
