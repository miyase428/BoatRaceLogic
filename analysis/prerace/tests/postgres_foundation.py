"""Disposable PostgreSQL 17 integration. No real DB/credentials/network access."""
import argparse,copy,hashlib,json,os,secrets,shutil,subprocess,sys,tempfile,time,traceback
from datetime import datetime,timedelta
from pathlib import Path
import psycopg2
from psycopg2 import sql
from analysis.prerace.tests.input_fixtures import package,Signer,PLACES
from analysis.prerace.snapshot_contract import SCHEMA,B
from analysis.prerace.term_contract import digest,canonical
from analysis.prerace.generation_store import GenerationStore
from analysis.prerace.notices import NoticeJournal
from analysis.prerace.local_database import LocalDatabase
ROOT=Path(__file__).resolve().parents[3]
PG=Path('/usr/lib/postgresql/17/bin')


def main():
 ap=argparse.ArgumentParser();ap.add_argument('--audit',required=True);ap.add_argument('--runtime-settings',required=True);ap.add_argument('--places',default=','.join(PLACES));ap.add_argument('--quick',action='store_true');ap.add_argument('--only',default='');ap.add_argument('--flow-only',action='store_true');ap.add_argument('--flow-stage',choices=['full','daytime'],default='full');args=ap.parse_args();audit=Path(args.audit);audit.mkdir(mode=0o700,exist_ok=True)
 for key in list(os.environ):
  if key.startswith('PG'):os.environ.pop(key,None)
 root=Path('/tmp')/('prerace-integration-'+secrets.token_hex(8));root.mkdir(mode=0o700);root.chmod(0o700);data=root/'pgdata';sock=root/'socket';sock.mkdir(mode=0o700);assets=root/'assets';assets.mkdir(mode=0o700);storepath=root/'store';storepath.mkdir(mode=0o700)
 results={};details={};conn=None;started=False
 def record(name,fn):
  if args.only and name not in args.only.split(','):return
  try:details[name]=fn();results[name]='PASS';print(name,'PASS',flush=True)
  except Exception as e:results[name]='FAIL';details[name]={'type':type(e).__name__,'message':str(e)[:700],'trace':traceback.format_exc()[-1800:]};print(name,'FAIL',type(e).__name__,str(e)[:250],flush=True)
 def save():
  p=audit/'postgres-foundation.json';p.write_text(json.dumps({'results':results,'details':details,'artificial_only':True,'real_db_writes':False},indent=2,default=str));p.chmod(0o600)
 try:
  subprocess.run([str(PG/'initdb'),'-D',str(data),'-U','fixture_admin','--auth-local=trust','--auth-host=reject','--no-locale','--encoding=UTF8'],check=True,capture_output=True)
  subprocess.run([str(PG/'pg_ctl'),'-D',str(data),'-l',str(root/'server.log'),'-o',"-c listen_addresses='' -c unix_socket_directories="+str(sock)+' -p 25489 -c max_connections=20 -c shared_buffers=32MB','-w','start'],check=True,capture_output=True);started=True
  admin=psycopg2.connect(host=str(sock),port=25489,user='fixture_admin',dbname='postgres');admin.autocommit=True
  with admin.cursor()as c:c.execute('CREATE DATABASE prerace_fixture')
  admin.close();conn=psycopg2.connect(host=str(sock),port=25489,user='fixture_admin',dbname='prerace_fixture');conn.autocommit=True
  types=json.loads((Path(__file__).with_name('fixture_schema.json')).read_text());types.update(SCHEMA['tables'])
  with conn.cursor()as c:
   c.execute('CREATE SCHEMA boat_race')
   for table,cols in types.items():
    if not cols:continue
    c.execute(sql.SQL('CREATE TABLE boat_race.{} ({})').format(sql.Identifier(table),sql.SQL(',').join(sql.SQL('{} {} {}').format(sql.Identifier(x['name']),sql.SQL(x['type']),sql.SQL(('NOT NULL'if not x['nullable']else'')+(' DEFAULT now()'if x['name']=='rebuilt_at'else'')))for x in cols)))
  with conn.cursor()as c:
   keys={**SCHEMA['primary_keys'],'race_master':['race_code'],'race_result_detail':['race_code','lane_number'],'race_payouts':['race_code'],'exhibition_live':['race_code','entry_course'],'race_history_fact':['race_code'],'sum_history_fact':['race_code','course']}
   for table,cols in keys.items():c.execute(sql.SQL('ALTER TABLE boat_race.{} ADD PRIMARY KEY ({})').format(sql.Identifier(table),sql.SQL(',').join(map(sql.Identifier,cols))))
  p=package(assets,places=PLACES);signer=Signer(root);notice,idx,event,ix,es=signer.notice(p);store=GenerationStore(storepath);NoticeJournal(store.root/'notices').observe(idx,event,index_signature=ix,event_signature=es,trust=signer.trust,now=datetime.fromisoformat(p['as_of']));receipt=store.accept(p,notice,assets,scope={'kind':'current_inputs','from':'2026-12-05','to':'2026-12-05','max_rows':1000});gid=receipt['generation_id']
  def insert(table,rows):
   if not rows:return
   cols=list(rows[0]);q=sql.SQL('INSERT INTO boat_race.{} ({}) VALUES ({})').format(sql.Identifier(table),sql.SQL(',').join(map(sql.Identifier,cols)),sql.SQL(',').join([sql.Placeholder()]*len(cols)))
   with conn.cursor()as c:c.executemany(q,[[row[k]for k in cols]for row in rows])
  for t in B:insert(t,p['tables'][t])
  for ds in p['term_datasets']:insert('racer_results',ds['rows'])
  insert('race_master',[{'race_code':x['race_code'],'race_date':x['race_date'],'stadium_name':x['stadium_name']}for x in p['races']])
  for offset in range(1,31):
   target=(datetime(2026,12,5)-timedelta(days=offset)).date().isoformat();h=package(assets,places=PLACES,target=target,kind='history_b',asof=datetime.fromisoformat('2026-12-05T08:00:00+09:00'))
   for t in B:insert(t,h['tables'][t])
   masters=[];rr=[];ex=[]
   for race in h['races']:
    code=race['race_code'];masters.append({'race_code':code,'race_date':target,'race_day':target,'stadium_name':race['venue'],'race_number':'1'})
    boats=[x for x in h['tables']['race_entry']if x['race_code']==code]
    for boat in boats:
     lane=boat['lane_number'];rank=(lane+offset-2)%6+1
     rr.append({'race_code':code,'lane_number':lane,'player_id':boat['player_id'],'rank':str(rank),'entry_course':lane,'technique':['逃げ','差し','まくり','まくり差し','抜き','恵まれ'][offset%6]if rank==1 else None})
     ex.append({'race_code':code,'entry_course':lane,'player_id':boat['player_id'],'exhibition_time':str(6.70+lane*.01),'start_timing':'0.15','lap_time':str(36+lane*.1),'around_time':str(5+lane*.1),'straight_time':str(7+lane*.1),'created_date':target+' 08:00:00'})
   insert('race_master',masters);insert('race_result_detail',rr);insert('exhibition_live',ex)
  cfg={'format':'boatrace-prerace-local-db/v1','mode':'isolated-fixture','socket_dir':str(sock),'port':25489,'database':'prerace_fixture','user':'fixture_admin','data_directory':str(data),'state_roots':[],'legacy_root':None,'max_snapshot_age_seconds':300};config=root/'db.json';config.write_text(json.dumps(cfg));config.chmod(0o600)
  if args.flow_only:
   from analysis.prediction_flow.tests.integration import run
   record('step7de_flow',lambda:run(root,conn,cfg,p,assets,args.runtime_settings,audit,phase=args.flow_stage));save();return 1 if 'FAIL'in results.values()else 0
  def worker(extra):
   command=[sys.executable,'-B','-m','analysis.prerace.launch','--runtime-settings',args.runtime_settings,'--comparison-only','--db-config',str(config),'--store-root',str(storepath),'--generation',gid,'--asset-root',str(assets),*extra]
   q=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=90)
   if q.returncode:raise RuntimeError((q.stderr or q.stdout)[-1800:])
   value=json.loads(q.stdout);assert value['database_identity']['read_only']=='on';return value
  def readonly():
   with LocalDatabase(cfg,'2026-12-05')as db:
    assert db.identity['read_only']=='on'
    try:db.borrow().cursor().execute('DELETE FROM boat_race.race_entry');raise AssertionError('write accepted')
    except Exception as e:assert 'READ_QUERY_ALLOWLIST'in str(e)
    return db.identity
  record('verified_unix_readonly',readonly)
  def basic_parity():
   value=worker(['--race-code','20261205KRY01','--term-mode','official-effective']);assert len(value['primary'])==6 and len(value['base_win_rate']['boats'])==6
   baseline=root/'baseline-basic.php';baseline.write_text('<?php $c=json_decode(file_get_contents($argv[1]),true);$p=new PDO("pgsql:host=".$c["socket_dir"].";port=".$c["port"].";dbname=prerace_fixture","fixture_admin",null,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION]);$p->exec("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY");function getPDO():PDO{global $p;return $p;}require '+json.dumps(str(ROOT/'web/logic/BaseWinRateLogic.php'))+';echo json_encode((new BaseWinRateLogic())->calculate("20261205KRY01"));$p->rollBack();')
   q=subprocess.run(['/usr/bin/php',str(baseline),str(config)],capture_output=True,text=True,timeout=20);assert q.returncode==0,q.stderr;assert json.loads(q.stdout)==value['base_win_rate'];return {'six_boats':True,'base_original_output_equal':True,'primary_formula_verbatim_test':'unit','performance':value['performance']}
  record('primary_base_course',basic_parity)
  model_outputs={}
  for place in filter(None,args.places.split(',')):
   def run(place=place):
    value=worker(['--place',place,'--term-mode','legacy-replay']);baseline=worker(['--place',place,'--term-mode','legacy-replay','--baseline-fixture']);assert value['output']==baseline['output'];model_outputs[place]=value;return {'sha256':value['unchanged_model_sha256'],'model_targets':value['preex_model_targets'],'output_sha256':value['output_sha256'],'performance':value['performance'],'legacy_output_equal':True}
   record('model_'+place,run);save()
  if not args.quick:record('official_2604_candidate',lambda:worker(['--place','KRY','--term-mode','official-effective']))
  # Poison only this artificial disposable database. Ordinary model outputs must not change.
  poison=[]
  for boat in p['tables']['race_entry']:
   lane=boat['lane_number'];poison.append({'race_code':boat['race_code'],'player_id':boat['player_id'],'entry_course':7-lane,'exhibition_time':'6.80','start_timing':'0.16','lap_time':'36.5','around_time':'5.5','straight_time':'7.5','created_date':'2026-12-05 08:00:00'})
  insert('exhibition_live',poison)
  insert('race_result_detail',[{'race_code':b['race_code'],'lane_number':b['lane_number'],'player_id':b['player_id'],'rank':str(b['lane_number']),'entry_course':7-b['lane_number']}for b in p['tables']['race_entry']])
  def leak():
   value=worker(['--place','KRY','--term-mode','legacy-replay']);assert value['output']==model_outputs['KRY']['output'];baseline=worker(['--place','KRY','--term-mode','legacy-replay','--baseline-fixture']);assert baseline['output']!=value['output'];return {'local_output_unchanged':True,'original_base_reads_current_exhibition':True}
  if not args.quick:record('current_exhibition_leak_fence',leak)
  record('postex_and_tenkai_real_models',lambda:worker(['--race-code','20261205KRY01','--term-mode','legacy-replay','--post-fixture']))
  def history_overlay():
   h=package(assets,places=PLACES,target='2026-12-04',kind='history_b',asof=datetime.fromisoformat('2026-12-05T08:00:00+09:00'))
   # Current fixture already has that day. Exact duplicate overlay must not duplicate rows.
   with LocalDatabase(cfg,'2026-12-05',history_packages=[h])as db:
    with db.borrow().cursor()as c:c.execute('SELECT count(*) FROM boat_race.race_entry WHERE race_code=%s',('20261204KRY01',));assert c.fetchone()[0]==6
   return {'duplicate_overlay_no_duplicate':True}
  record('history_b_overlay',history_overlay)
  def missing_history():
   day1=package(assets,target='2026-11-03',kind='history_b',asof=datetime.fromisoformat('2026-12-05T08:00:00+09:00'));day2=package(assets,target='2026-11-04',kind='history_b',asof=datetime.fromisoformat('2026-12-05T08:00:00+09:00'));day1['scope']['to']='2026-11-04';day1['races']+=day2['races']
   for t in B:day1['tables'][t]+=day2['tables'][t]
   from analysis.prerace.snapshot_contract import validate_package,history_diff
   validate_package(day1,assets);diff=history_diff(day1,{t:[]for t in B});assert sum(x['insert']for x in diff.values())==36
   with LocalDatabase(cfg,'2026-12-05',history_packages=[day1])as db:
    with db.borrow().cursor()as c:c.execute('SELECT count(*) FROM boat_race.race_entry WHERE race_code=ANY(%s)',(['20261103KRY01','20261104KRY01'],));assert c.fetchone()[0]==12
    with db.connection.cursor()as c:c.execute('SELECT count(*) FROM boat_race.race_entry WHERE race_code=ANY(%s)',(['20261103KRY01','20261104KRY01'],));assert c.fetchone()[0]==0
   changed=package(assets,places=PLACES,target='2026-12-04',kind='history_b',asof=datetime.fromisoformat('2026-12-05T08:00:00+09:00'));changed['tables']['player_stats'][0]['national_win_rate']='9.99'
   try:LocalDatabase(cfg,'2026-12-05',history_packages=[changed]);raise AssertionError('changed accepted')
   except Exception as ex:assert 'HISTORY_CHANGED_OR_DESTINATION_ONLY'in str(ex)
   return {'two_day_overlay_insert_candidates':36,'no_base_table_insert':True,'changed_stops':True}
  record('history_b_two_day_missing_and_changed',missing_history)
  def actual_readonly():
   with LocalDatabase(cfg,'2026-12-05')as db:
    try:
     with db.connection.cursor()as c:c.execute('INSERT INTO boat_race.race_master (race_code) VALUES (%s)',('ARTIFICIAL-REJECT',))
     raise AssertionError('PostgreSQL allowed write')
    except psycopg2.errors.ReadOnlySqlTransaction:pass
   with conn.cursor()as c:c.execute("SELECT count(*) FROM boat_race.race_master WHERE race_code='ARTIFICIAL-REJECT'");assert c.fetchone()[0]==0
   return {'postgres_readonly_rejected_insert':True,'inserted_rows':0}
  record('postgres_readonly_enforced',actual_readonly)
  def polluted_environment():
   old={k:os.environ.get(k)for k in ['PGHOST','PGPORT','PGDATABASE','PGUSER','PGSERVICE']}
   try:
    os.environ.update(PGHOST='192.168.0.208',PGPORT='5432',PGDATABASE='devdb',PGUSER='wrong',PGSERVICE='missing')
    with LocalDatabase(cfg,'2026-12-05')as db:assert db.identity['database']=='prerace_fixture';assert db.identity['unix_socket']==str(sock)
    return {'inherited_production_environment_ignored':True,'local_identity_verified':True}
   finally:
    for k,v in old.items():
     if v is None:os.environ.pop(k,None)
     else:os.environ[k]=v
  record('production_environment_no_fallback',polluted_environment)
  def deny_network():
   script="from analysis.prerace.local_database import LocalDatabase;from analysis.prerace.model_runtime import install_local_io;import json,sys,socket,psycopg2;cfg=json.load(open(sys.argv[1]));\nwith LocalDatabase(cfg,'2026-12-05')as db:\n install_local_io(db)\n for action in [lambda:socket.socket(socket.AF_INET),lambda:socket.socket(socket.AF_INET6),lambda:psycopg2.connect(host='192.168.0.208')]:\n  try:action();raise AssertionError('network allowed')\n  except Exception as ex:assert 'FORBIDDEN'in str(ex)or 'IDENTITY_MISMATCH'in str(ex)\n print('denied-before-connect')"
   settings=json.loads(Path(args.runtime_settings).read_text())['modern191'];env={**os.environ,'LD_LIBRARY_PATH':settings['native_library_dir']};q=subprocess.run([str(Path(settings['root'])/'bin/python'),'-B','-c',script,str(config)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=20);assert q.returncode==0,q.stderr;assert q.stdout.strip()=='denied-before-connect';return {'ipv4_ipv6_and_wrong_db_denied_before_connect':True}
  record('prediction_network_denial',deny_network)
  def facts():
   # Independent subprocess because its model I/O hooks intentionally last one worker.
   script="from analysis.prerace.local_database import LocalDatabase;from analysis.prerace.derived_history import prepare_facts;import json,sys;cfg=json.load(open(sys.argv[1]));\nwith LocalDatabase(cfg,'2026-12-05')as db: print(json.dumps(prepare_facts(db,['KRY','SME']),default=str))"
   settings=json.loads(Path(args.runtime_settings).read_text())['modern191'];env={**os.environ,'LD_LIBRARY_PATH':settings['native_library_dir'],'OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1'}
   q=subprocess.run([str(Path(settings['root'])/'bin/python'),'-B','-c',script,str(config)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=90)
   if q.returncode:raise RuntimeError(q.stderr[-1600:])
   v=json.loads(q.stdout);assert len(v['race_history_fact'])==360 and v['sum_history_fact'];assert all(x['race_date']<'2026-12-05'for x in v['race_history_fact'])
   # Materialize into separate fixture-only tables, not the real or source fact tables.
   with conn.cursor()as c:
    c.execute('CREATE SCHEMA rebuilt_fixture')
    for table in ['race_history_fact','sum_history_fact']:
     c.execute(sql.SQL('CREATE TABLE rebuilt_fixture.{} (LIKE boat_race.{} INCLUDING ALL)').format(sql.Identifier(table),sql.Identifier(table)))
     rows=v[table];cols=list(rows[0]);query=sql.SQL('INSERT INTO rebuilt_fixture.{} ({}) VALUES ({})').format(sql.Identifier(table),sql.SQL(',').join(map(sql.Identifier,cols)),sql.SQL(',').join([sql.Placeholder()]*len(cols)));c.executemany(query,[[x[k]for k in cols]for x in rows]);c.execute(sql.SQL('SELECT count(*) FROM rebuilt_fixture.{}').format(sql.Identifier(table)));assert c.fetchone()[0]==len(rows)
     c.execute(sql.SQL('SELECT {} FROM rebuilt_fixture.{} ORDER BY {}').format(sql.SQL(',').join(map(sql.Identifier,cols)),sql.Identifier(table),sql.SQL(',').join(map(sql.Identifier,['race_code']+(['course']if table=='sum_history_fact'else[])))))
     fetched=[dict(zip(cols,row))for row in c.fetchall()]
     from datetime import timezone
     def normalize(row):
      out={}
      for k,value in row.items():
       if k=='rebuilt_at':value=(datetime.fromisoformat(value)if isinstance(value,str)else value).astimezone(timezone.utc).isoformat()
       elif hasattr(value,'isoformat'):value=value.isoformat()
       out[k]=value
      return out
     assert [normalize(x)for x in fetched]==[normalize(x)for x in rows]
   return {'race_fact_rows':len(v['race_history_fact']),'sum_fact_rows':len(v['sum_history_fact']),'hashes':v['semantic_sha256'],'isolated_materialization':True,'all_columns_readback_equal':True,'existing_fact_tables_untouched':True}
  record('derived_facts',facts)
  save()
 finally:
  if conn:conn.close()
  if started:subprocess.run([str(PG/'pg_ctl'),'-D',str(data),'-m','fast','-w','stop'],capture_output=True,timeout=20)
  if root.parent==Path('/tmp')and root.name.startswith('prerace-integration-'):shutil.rmtree(root)
  results['private_instance_cleaned']='PASS'if not root.exists()else'FAIL';save()
 return 1 if 'FAIL'in results.values()else 0
if __name__=='__main__':raise SystemExit(main())
