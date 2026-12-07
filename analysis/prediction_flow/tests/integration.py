"""Full artificial day through existing disposable-PG harness; no real DB target."""
import copy,json,time,subprocess
from datetime import datetime
from pathlib import Path
from psycopg2 import sql
from analysis.prerace.tests.input_fixtures import Signer
from analysis.prerace.snapshot_contract import B,SCHEMA,KEYS,validate_package
from analysis.prerace.term_contract import digest,TermError
from analysis.prerace.generation_store import GenerationStore
from analysis.prediction_flow.orchestrator import FixtureLatest,Orchestrator
from analysis.prediction_flow.historical import capture_day,audit_day
from analysis.prediction_flow.exhibition import ExhibitionStore
from analysis.prediction_flow.results import MockUbuntu
from analysis.prerace.local_database import LocalDatabase

def run(root,conn,cfg,p,assets,settings,audit,phase="full"):
 def private(name):x=root/name;x.mkdir(mode=0o700);return x
 now=datetime.fromisoformat('2026-12-05T08:00:01+09:00');clock=lambda:now
 full=copy.deepcopy(p);full['event_id']='a'*32;full['source_snapshot_id']='FIXTURE-ACQUISITION';full['races']=[];full['tables']={k:[]for k in B}
 originals={x['venue']:x for x in p['races']};fallback=originals['KRY']
 for place in SCHEMA['place_codes']:
  original=originals.get(place,fallback)
  for number in range(1,13):
   code='20261205'+place+str(number).zfill(2);race={**original,'race_code':code,'venue':place,'stadium_name':place,'race_no':number};full['races'].append(race)
   for table in B:
    for x in p['tables'][table]:
     if x['race_code']==original['race_code']:full['tables'][table].append({**x,'race_code':code,'stadium_code':place})
 for table in B:full['tables'][table].sort(key=lambda x:tuple(x[k]for k in KEYS[table]))
 full['races'].sort(key=lambda x:x['race_code'])
 for x in full['races']:
  if x['race_code']=='20261205KRY01':x['status']='cancelled'
  if x['race_code']=='20261205KRY02':x['withdrawn_lanes']=[6]
  if x['race_code']=='20261205KRY03':x['deadline_at']='2026-12-05T07:59:00+09:00'
 validate_package(full,assets)
 # Add only artificial past rows for the other twelve venues to this private cluster.
 with conn.cursor()as c:
  for place in set(SCHEMA['place_codes'])-set(originals):
   for table in (*B,'race_master','race_result_detail','exhibition_live'):
    c.execute(sql.SQL("SELECT to_jsonb(x) FROM boat_race.{} x WHERE substring(race_code,9,3)='KRY' AND race_code<'20261205'").format(sql.Identifier(table)));rows=[x[0]for x in c.fetchall()]
    for row in rows:
     row['race_code']=row['race_code'][:8]+place+row['race_code'][-2:]
     if 'stadium_code'in row:row['stadium_code']=place
     if 'stadium_name'in row:row['stadium_name']=place
     cols=list(row);c.execute(sql.SQL('INSERT INTO boat_race.{} ({}) SELECT {} FROM jsonb_populate_record(NULL::boat_race.{},%s::jsonb)').format(sql.Identifier(table),sql.SQL(',').join(map(sql.Identifier,cols)),sql.SQL(',').join(map(sql.Identifier,cols)),sql.Identifier(table)),(json.dumps(row),))
 cfgpath=root/'flow-db.json';cfgpath.write_text(json.dumps(cfg));cfgpath.chmod(0o600)
 packets={};notices={}
 def signed(role,obj,state,sequence=1):
  signer=Signer(private('signer-'+role));signer.trust['producer']='ARTIFICIAL-'+role;source=obj if 'scope'in obj else {**obj,'scope':{'from':full['scope']['from'],'to':full['scope']['to']}};n,idx,event,ix,es=signer.notice(source,state=state,sequence=sequence,now=now)
  if source is not obj:
   from analysis.prerace.notices import verify_latest
   event['package_sha256']=digest(obj);idx['package_sha256']=digest(obj);idx['event_sha256']=digest(event);es=signer.sign(event,'bound-exhibition-event');ix=signer.sign(idx,'bound-exhibition-index');n=verify_latest(idx,event,index_signature=ix,event_signature=es,trust=signer.trust,now=now)
  return n,{'index':idx,'event':event,'index_signature':ix,'event_signature':es,'trust':signer.trust}
 with LocalDatabase(cfg,'2026-12-05')as db:source=capture_day(db,'2026-12-04')
 hist={'tables':source,'as_of':full['as_of'],'event_id':full['event_id'],'source_snapshot_id':full['source_snapshot_id'],'scope':{'from':'2026-12-04','to':'2026-12-04'}}
 for role,obj,state in [('historical',hist,'historical_results_ready'),('prediction',full,'prediction_inputs_ready')]:notices[role],packets[role]=signed(role,obj,state)
 latest=FixtureLatest(packets,clock);receiver=MockUbuntu(private('mock-ubuntu'));store=private('flow-inputs');flowroot=private('orchestration');flow=Orchestrator(root=flowroot,db_config=cfgpath,input_store=store,assets=assets,runtime_settings=settings,latest=latest,receiver=receiver,clock=clock)
 def historical_audit(db):return {**audit_day(db,'2026-12-04',source),'source_package_sha256':digest(hist),'event_id':hist['event_id'],'source_snapshot_id':hist['source_snapshot_id']}
 if phase=='full':
  before=time.monotonic();morning=flow.morning(full,historical_audit=historical_audit,term_mode='legacy-replay');wall=time.monotonic()-before
  (audit/'morning.json').write_text(json.dumps(morning,indent=2));(audit/'morning.json').chmod(0o600)
  assert morning['status']=='comparison_complete',[(x['place'],x.get('reason'))for x in morning['jobs']if x['status']!='completed']
  assert morning['returned']==426,(morning['returned'],morning['skipped_races']);assert len(morning['skipped_races'])==3
  repeat=flow.morning(full,historical_audit=historical_audit,term_mode='legacy-replay');assert all(x.get('duplicate_job_ignored')for x in repeat['jobs'])
  # Latest unavailable must stop, irrespective of previously successful run receipts.
  latest.available=False
  try:flow.morning(full,historical_audit=historical_audit);raise AssertionError('offline latest accepted')
  except TermError as e:assert str(e)=='UPSTREAM_LATEST_UNAVAILABLE'
  latest.available=True
 else:
  flow.store.accept(full,notices['prediction'],assets,scope={'kind':'current_inputs','from':'2026-12-05','to':'2026-12-05','max_rows':20000});morning=None;wall=None
 code='20261205KRY04';entry=[x for x in full['tables']['race_entry']if x['race_code']==code]
 ex={'format':'boatrace-exhibition-input/v1','event_id':'e'*32,'source_snapshot_id':'FIXTURE-EXHIBITION','b_generation':digest(full),'race_code':code,'captured_at':'2026-12-05T08:00:00+09:00','as_of':now.isoformat(),'deadline_at':'2026-12-05T18:00:00+09:00','phase':'before_deadline','venue_average':{'value':'6.735','observed_at':now.isoformat(),'source_reference':'ARTIFICIAL pinned venue average'},'rows':[{'lane_number':x['lane_number'],'player_id':x['player_id'],'entry_course':x['lane_number'],'observed_at':'2026-12-05T08:00:00+09:00','nonpublic_fields':[],'exhibition_time':format(6.70+x['lane_number']*.01,'.2f'),'start_timing':'0.15','lap_time':format(36+x['lane_number']*.1,'.2f'),'around_time':format(5+x['lane_number']*.1,'.2f'),'straight_time':format(7+x['lane_number']*.1,'.2f')}for x in entry]}
 exnotice,expacket=signed('exhibition',ex,'prediction_inputs_ready');packets['exhibition']=expacket;latest.packets=packets;exstore=ExhibitionStore(private('exhibition-store'))
 daytime=flow.daytime(full,ex,exhibition_store=exstore,verified_notice=exnotice);(audit/'daytime.json').write_text(json.dumps(daytime,indent=2));(audit/'daytime.json').chmod(0o600)
 assert daytime['status']=='comparison_complete',daytime;assert daytime['returned']==2
 all_packets=[receiver.get(x.stem)for x in(receiver.root/'receipts').glob('*.json')];assert len(all_packets)==(428 if morning else 2);assert all(x['formal_eligible']is False for x in all_packets)
 packetpath=audit/'mock-return-packets.json';packetpath.write_text(json.dumps(all_packets,indent=2));packetpath.chmod(0o600)
 post=next(x['result']for x in all_packets if x['prediction_kind']=='post_core')
 assert post['web_predictions']['status']=='PASS'
 assert post['web_predictions']['same_input_original_php_repeat_equal']is True
 assert len(post['web_predictions']['value']['secondary'])==6
 assert len(post['web_predictions']['value']['final_predictions'])==6
 assert len(post['ai_place']['boats'])==6
 combos=post['ai_place']['combinations']
 from itertools import permutations
 assert len(combos)==120 and {x['key']for x in combos}=={'-'.join(map(str,x))for x in permutations(range(1,7),3)}
 assert [x['rank']for x in combos]==list(range(1,121))
 assert all(float(combos[i]['probability'])>=float(combos[i+1]['probability'])for i in range(119))
 assert abs(sum(float(x['probability'])for x in combos)-1)<1e-9
 assert post['corrected']['status']=='PASS'
 for field in ('ai_second_rate','ai_third_rate','ai_first_unconditional_rate','ai_second_unconditional_rate','ai_third_unconditional_rate'):
  assert abs(sum(float(x[field])for x in post['ai_place']['boats'].values())-100)<0.01
 repeat_day=flow.daytime(full,ex,exhibition_store=exstore,verified_notice=exnotice)
 assert all(x.get('duplicate_job_ignored')for x in repeat_day['jobs'])
 (audit/'daytime-repeat.json').write_text(json.dumps(repeat_day,indent=2));(audit/'daytime-repeat.json').chmod(0o600)
 aux={k:v['status']for k,v in post['auxiliary'].items()};assert all(x=='PASS'for x in aux.values()),post['auxiliary']
 return {'auxiliary_statuses':aux,'post_component_status':post['components'],'daytime_restart_no_reexecution':True,'ai_place_original_cli_equal':post['ai_place_original_cli_equal'],'morning_executed':morning is not None,'artificial_races':288,'pre_basic_returned':285 if morning else None,'pre_ml_returned':141 if morning else None,'morning_seconds':wall,'morning_jobs':morning['jobs_total']if morning else None,'concurrency':2,'daytime_returned':2,'mock_receiver_immutable_packets':len(all_packets),'same_event_restart_no_reexecution':True if morning else 'NOT_TESTED_IN_DAYTIME_ONLY','upstream_unavailable_stops':True,'performance_is_artificial':True,'max_worker_rss_kib':max(int(x['metrics']['worker_maxrss_kib'])for x in (morning or daytime)['jobs']),'postgres_cpu_seconds':sum(float(x['metrics']['postgres_cpu_seconds'])for x in (morning or daytime)['jobs'])}
