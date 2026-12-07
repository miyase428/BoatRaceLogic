"""Three-venue simultaneous exhibition test using real fixture model workers.
The Ubuntu NoticeProducer library is used directly for a common artificial
acquisition ID; PR3's operational STEP7-A/B linkage gap remains a hard hold.
"""
import copy,json,os,time,threading,tempfile,resource,hashlib
from datetime import datetime,timedelta
from pathlib import Path
from psycopg2 import sql
from analysis.prerace.term_contract import digest,TermError,read_json,instant
from analysis.prerace.snapshot_contract import B,KEYS,SCHEMA
from analysis.prerace.generation_store import GenerationStore
from analysis.prerace.notices import NoticeJournal
from analysis.prerace.local_database import LocalDatabase
from analysis.prerace.tests.input_fixtures import Signer
from analysis.prediction_flow.orchestrator import Orchestrator
from analysis.prediction_flow.exhibition import ExhibitionStore
from analysis.prediction_flow.historical import capture_day,audit_day
from analysis.bridge_adapters.transport import ChallengeChannel,UnixFixtureTransport
from analysis.bridge_adapters.delivery import LatestDelivery,ReturnDelivery
from analysis.bridge_adapters.queue import ExhibitionQueue,ticket_from_inputs
from analysis.bridge_adapters.tests.unix_fixture import load_producer,UnixBridgeFixture
from analysis.bridge_adapters.tests.test_bridge import FixtureSource

ROOT=Path(__file__).resolve().parents[3]
def run(root,conn,cfg,p,assets,settings,audit,phase='daytime'):
 pins=read_json(ROOT/'config/ubuntu_bridge_source.json')
 receiver_type=load_producer(os.environ['BOATRACE_BRIDGE_PRODUCER_SOURCE'],pins['files'])
 from step7_bridge.snapshot import export_prerace
 from step7_bridge.notices import NoticeProducer
 def private(path):path.mkdir(mode=0o700);return path
 full=copy.deepcopy(p);full['races']=[];full['tables']={k:[]for k in B}
 originals={x['venue']:x for x in p['races']};fallback=originals['KRY']
 for place in SCHEMA['place_codes']:
  origin=originals.get(place,fallback)
  for number in range(1,13):
   code='20261205'+place+str(number).zfill(2);full['races'].append({**origin,'race_code':code,'venue':place,'stadium_name':place,'race_no':number})
   for table in B:
    full['tables'][table]+=[{**x,'race_code':code,'stadium_code':place}for x in p['tables'][table]if x['race_code']==origin['race_code']]
 for t in B:full['tables'][t].sort(key=lambda x:tuple(x[k]for k in KEYS[t]))
 full['races'].sort(key=lambda x:x['race_code'])
 base=datetime.fromisoformat('2026-12-05T08:00:01+09:00')
 for race in full['races']:
  if race['race_code']in ('20261205KRY04','20261205TMG04'):race['deadline_at']=(base+timedelta(seconds=180)).isoformat()
  if race['race_code']=='20261205OMR04':race['deadline_at']=(base+timedelta(seconds=1)).isoformat()
 # The same full 24x12 current catalog/history shape as the accepted baseline.
 with conn.cursor()as c:
  for place in set(SCHEMA['place_codes'])-set(originals):
   for table in (*B,'race_master','race_result_detail','exhibition_live'):
    c.execute(sql.SQL("SELECT to_jsonb(x) FROM boat_race.{} x WHERE substring(race_code,9,3)='KRY' AND race_code<'20261205'").format(sql.Identifier(table)));rows=[x[0]for x in c.fetchall()]
    for row in rows:
     row['race_code']=row['race_code'][:8]+place+row['race_code'][-2:]
     if 'stadium_code'in row:row['stadium_code']=place
     if 'stadium_name'in row:row['stadium_name']=place
     cols=list(row);c.execute(sql.SQL('INSERT INTO boat_race.{} ({}) SELECT {} FROM jsonb_populate_record(NULL::boat_race.{},%s::jsonb)').format(sql.Identifier(table),sql.SQL(',').join(map(sql.Identifier,cols)),sql.SQL(',').join(map(sql.Identifier,cols)),sql.Identifier(table)),(json.dumps(row),))
 source=FixtureSource(full)
 catalog={'format':'boatrace-observed-race-catalog/v1','captured_at':full['captured_at'],'as_of':full['as_of'],'source_reference':'ARTIFICIAL 288 catalog','races':full['races']}
 full=export_prerace(source,kind='current_inputs',lower='2026-12-05',upper='2026-12-05',catalog=catalog,term_manifests=[x['manifest']for x in p['term_datasets']],event_id=p['event_id'],term_asset_root=assets)['package']
 config=root/'bridge-db.json';config.write_text(json.dumps(cfg));config.chmod(0o600)
 with LocalDatabase(cfg,'2026-12-05')as db:
  rows=capture_day(db,'2026-12-04');proof=audit_day(db,'2026-12-04',rows)
 assert proof['state']=='verified_equal'
 a={'tables':rows,'event_id':full['event_id'],'source_snapshot_id':full['source_snapshot_id'],'as_of':full['as_of'],'scope':{'from':'2026-12-04','to':'2026-12-04'}}
 epoch=[time.monotonic()];clock=lambda:base+timedelta(seconds=time.monotonic()-epoch[0])
 with tempfile.TemporaryDirectory(prefix='bridge-fixture-')as td:
  peerroot=Path(td);peerroot.chmod(0o700);signer=Signer(peerroot)
  def producer(name,package,state,scope):
   pub=NoticeProducer(peerroot/name,producer=signer.trust['producer'],epoch=signer.trust['epoch'],identity=signer.trust['identity'],signing_key=signer.key,fixture=True)
   pub.publish(state=state,scope=scope,source_snapshot_id=package['source_snapshot_id'],package_sha256=digest(package),event_id=package['event_id'],finished_at=base,issued_at=base)
   return pub
  ap=producer('a',a,'historical_results_ready',a['scope']);bp=producer('b',full,'prediction_inputs_ready',full['scope'])
  streams={'historical':{'root':ap.root,'package':a},'prediction':{'root':bp.root,'package':full}}
  exhibitions={};pubs={}
  for i,place in enumerate(('KRY','TMG','OMR')):
   code='20261205'+place+'04';entry=[x for x in full['tables']['race_entry']if x['race_code']==code]
   ex={'format':'boatrace-exhibition-input/v1','event_id':('c','d','e')[i]*32,'source_snapshot_id':'ARTIFICIAL-EX-'+place,'b_generation':digest(full),'race_code':code,'captured_at':base.isoformat(),'as_of':base.isoformat(),'deadline_at':next(x['deadline_at']for x in full['races']if x['race_code']==code),'phase':'before_deadline','venue_average':{'value':'6.735','observed_at':base.isoformat(),'source_reference':'ARTIFICIAL pinned average'},'rows':[{'lane_number':x['lane_number'],'player_id':x['player_id'],'entry_course':x['lane_number'],'observed_at':base.isoformat(),'nonpublic_fields':[],'exhibition_time':format(6.70+x['lane_number']*.01,'.2f'),'start_timing':'0.15','lap_time':format(36+x['lane_number']*.1,'.2f'),'around_time':format(5+x['lane_number']*.1,'.2f'),'straight_time':format(7+x['lane_number']*.1,'.2f')}for x in entry]}
   ep=producer('ex-'+place,ex,'prediction_inputs_ready',full['scope']);pubs[code]=ep;exhibitions[digest(ex)]=ex
   streams['exhibition:'+code]={'root':ep.root,'packages':{digest(ex):ex}}
  receiver=receiver_type(peerroot/'receiver')
  with UnixBridgeFixture(peerroot,signer=signer,clock=clock,streams=streams,receiver=receiver)as peer:
   trust={k:v for k,v in signer.trust.items()if k not in ('fixture','max_age_seconds')};trust['max_age_seconds']=30
   channel=ChallengeChannel(root=peerroot/'channel',transport=UnixFixtureTransport(peer.path,timeout=10),trust=trust,clock=clock)
   returned=ReturnDelivery(channel,peerroot/'outbox')
   bootstrap=LatestDelivery(channel,trust_by_stream={x:signer.trust for x in ('historical','prediction')},root=peerroot/'initial-delivery',clock=clock)
   journalroot=private(peerroot/'initial-journal');notice=bootstrap.refresh(NoticeJournal(journalroot))['prediction']
   inputroot=private(root/'bridge-inputs');GenerationStore(inputroot).accept(full,notice,assets,scope={'kind':'current_inputs','from':'2026-12-05','to':'2026-12-05','max_rows':20000})
   epoch[0]=time.monotonic()
   queue=ExhibitionQueue(root/'ex-queue',clock=clock,workers=2);tickets={}
   def ticket(ex):
    return ticket_from_inputs(full,ex,clock().isoformat())
   for ex in list(exhibitions.values()):
    t=ticket(ex);queue.enqueue(t);tickets[ex['race_code']]=t
   generation_lock=threading.RLock();summaries=[];updates=[]
   persistent_notices=peerroot/'persistent-notices'
   def update():
    time.sleep(2)
    old=next(ex for ex in exhibitions.values()if ex['race_code']=='20261205KRY04');new=copy.deepcopy(old)
    now=clock().isoformat();new.update(event_id='f'*32,source_snapshot_id='ARTIFICIAL-EX-KRY-v2',as_of=now,captured_at=now)
    for row in new['rows']:row['observed_at']=now
    new['venue_average']['observed_at']=now
    with generation_lock:
     exhibitions[digest(new)]=new;streams['exhibition:'+new['race_code']]['packages'][digest(new)]=new
     pubs[new['race_code']].publish(state='prediction_inputs_ready',scope=full['scope'],source_snapshot_id=new['source_snapshot_id'],package_sha256=digest(new),event_id=new['event_id'],finished_at=instant(now),issued_at=instant(now))
     t=ticket(new);queue.enqueue(t);updates.append(digest(new))
   updater=threading.Thread(target=update);updater.start()
   def compute(t):
    with generation_lock:ex=exhibitions[t['exhibition_generation']]
    work=private(root/('flow-'+t['exhibition_generation'][:16]))
    latest=LatestDelivery(channel,trust_by_stream={x:signer.trust for x in ('historical','prediction','exhibition')},root=work/'delivery',clock=clock,selectors={'exhibition':{'race_code':t['race_code']}},journal_root=persistent_notices)
    # One worker per race; the outer global queue enforces total parallelism two.
    flow=Orchestrator(root=private(work/'orchestration'),db_config=config,input_store=inputroot,assets=assets,runtime_settings=settings,latest=latest,receiver=returned,clock=clock,workers=1,memory_budget_mib=384,guard=lambda:queue.assert_current(t))
    verified=latest.refresh(flow.journal)['exhibition']
    result=flow.daytime(full,ex,exhibition_store=__import__('analysis.prediction_flow.exhibition',fromlist=['ExhibitionStore']).ExhibitionStore(private(work/'ex-store')),verified_notice=verified)
    summaries.append(result);queue.assert_current(t)
    if result['status']!='comparison_complete':raise TermError('ISOLATED_FLOW_COMPONENT_HELD')
    return result
   start=time.monotonic();cpu=resource.getrusage(resource.RUSAGE_CHILDREN)
   result=queue.run(compute);updater.join(5)
   assert not updater.is_alive()
   assert result['max_parallel_jobs']==2
   statuses=[x['status']for x in result['jobs']]
   assert statuses.count('completed')==2 and 'superseded'in statuses and 'expired'in statuses,result
   # Restart neither re-sends completed results nor retries expired/superseded work.
   repeat=ExhibitionQueue(queue.root,clock=clock).run(lambda _:(_ for _ in ()).throw(AssertionError('unexpected replay')))
   assert repeat['jobs']==[]
   stored=[]
   for receipt in(receiver.store.root/'receipts').glob('*.json'):
    key=receipt.stem;stored.append(read_json(receiver.store.root/'objects'/key/'payload.json'))
   assert len(stored)==4,len(stored)
   old=tickets['20261205KRY04']['exhibition_generation']
   assert all(x['exhibition_generation']!=old and x['formal_eligible']is False for x in stored)
   assert not returned.store.pending()and not channel.pending()
   after=resource.getrusage(resource.RUSAGE_CHILDREN)
   metrics={'queue':result,'completed_race_flows':summaries,'owned_child_cpu_seconds':after.ru_utime+after.ru_stime-cpu.ru_utime-cpu.ru_stime,'owned_child_maxrss_kib_reference':after.ru_maxrss,'child_rss_is_not_aggregate_peak':True,'mock_ubuntu_objects':len(stored),'notice_transport_requests':len(peer.requests),'restarted_no_reexecution':True,'old_generation_returned':False,'source_catalog_races':288,'actual_prediction_races':3,'fixture_only':True,'operational_readiness_link':'BLOCKED; test directly uses library with one artificial acquisition identity'}
   (audit/'simultaneous-exhibitions.json').write_text(json.dumps(metrics,indent=2,default=str));(audit/'simultaneous-exhibitions.json').chmod(0o600)
   return {'queue_statuses':statuses,'max_parallel_jobs':2,'seconds':time.monotonic()-start,'returned':len(stored),'restarted_no_reexecution':True,'fixture_only':True}
