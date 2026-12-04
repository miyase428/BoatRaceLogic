#!/usr/bin/env python3
"""Opt-in full product CLI on a newly-created private Unix-only PostgreSQL cluster.
SSH transport is a local fixture proxy, never a real SSH/authentication test.
"""
import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import threading
import select
import struct
from datetime import datetime
from zoneinfo import ZoneInfo

REPO=Path(__file__).resolve().parents[3]
PG=Path('/usr/lib/postgresql/17/bin')


PROXY = r"""#!/usr/bin/python3
import os,socket,sys,threading,select
from pathlib import Path
args=sys.argv[1:]
if not args or args[-1]!='boatrace_sync_ssh@fixture.invalid':raise RuntimeError('Fixture host only')
forward=args[args.index('-L')+1]
if forward!='127.0.0.1:25490:127.0.0.1:5432':raise RuntimeError('Fixture forwarding only')
root=Path(__file__).resolve().parent.parent
if not root.name.startswith('boat-permit-pg-') or root.parent!=Path('/tmp') or not (root/'pgdata/postmaster.pid').exists():raise RuntimeError('No private fixture instance')
listener=socket.socket();listener.bind(('127.0.0.1',25490));listener.listen(10)
def relay(client):
 upstream=socket.socket(socket.AF_UNIX);upstream.connect(str(root/'socket/.s.PGSQL.25489'))
 try:
  while True:
   ready,_,_=select.select([client,upstream],[],[],10)
   if not ready:break
   for src in ready:
    data=src.recv(65536)
    if not data:return
    (upstream if src is client else client).sendall(data)
 finally:client.close();upstream.close()
while True:
 client,_=listener.accept();threading.Thread(target=relay,args=(client,),daemon=True).start()
"""

class CommitLossRelay:
 def __init__(self,root):self.root=root;self.directory=root/'target-proxy';self.stop=threading.Event();self.workers=[];self.sockets=[];self.connections=0;self.dropped=False
 def __enter__(self):
  self.directory.mkdir(mode=0o700);self.path=self.directory/'.s.PGSQL.25489';self.listener=socket.socket(socket.AF_UNIX);self.listener.bind(str(self.path));self.listener.listen(10);self.listener.settimeout(.1);self.thread=threading.Thread(target=self.accept,daemon=True);self.thread.start();return self
 def accept(self):
  while not self.stop.is_set():
   try:client,_=self.listener.accept()
   except socket.timeout:continue
   except OSError:break
   self.connections+=1;t=threading.Thread(target=self.relay,args=(client,),daemon=True);self.workers.append(t);t.start()
 def relay(self,client):
  upstream=socket.socket(socket.AF_UNIX);upstream.connect(str(self.root/'socket/.s.PGSQL.25489'));self.sockets.extend([client,upstream]);buf=b''
  try:
   while not self.stop.is_set():
    ready,_,_=select.select([client,upstream],[],[],.1)
    for stream in ready:
     data=stream.recv(65536)
     if not data:return
     if stream is client:upstream.sendall(data);continue
     buf+=data
     while len(buf)>=5:
      size=struct.unpack('!I',buf[1:5])[0]
      if not 4<=size<=16777216:raise RuntimeError('Invalid pgwire frame')
      if len(buf)<size+1:break
      frame,buf=buf[:size+1],buf[size+1:]
      if frame[:1]==b'C' and frame[5:]==b'COMMIT\0':self.dropped=True;return
      client.sendall(frame)
  except (OSError,ValueError):pass
  finally:
   for conn in (client,upstream):
    with contextlib.suppress(OSError):conn.shutdown(socket.SHUT_RDWR)
    conn.close()
 def __exit__(self,*exc):
  self.stop.set();self.listener.close()
  for conn in self.sockets:
   with contextlib.suppress(OSError):conn.shutdown(socket.SHUT_RDWR)
  self.thread.join(2)
  for worker in self.workers:worker.join(2)
  if self.thread.is_alive() or any(x.is_alive() for x in self.workers):raise RuntimeError('pgwire relay not reaped')
  self.path.unlink(missing_ok=True)


def main():
 parser=argparse.ArgumentParser();parser.add_argument('--run-isolated',action='store_true');parser.add_argument('--source-commit',required=True);a=parser.parse_args()
 if not a.run_isolated or not re.fullmatch('[a-f0-9]{40}',a.source_commit) or os.getuid()==0:parser.error('Explicit non-root fixture run required')
 subprocess.run(['git','merge-base','--is-ancestor',a.source_commit,'HEAD'],cwd=REPO,check=True)
 tracked=subprocess.check_output(['git','ls-tree','-r','--name-only',a.source_commit,'--','analysis/dashboard'],cwd=REPO,text=True).splitlines()
 product=sorted([p for p in tracked if not any(x in Path(p).parts for x in ('tests','validation')) and Path(p).suffix in ('.php','.py')]+['analysis/dashboard_files.py','analysis/dashboard_settings.py','config/place_map.php','web/venue_data.php','web/venue_data_dataset.php','web/assets/css/venue_data.css','web/assets/js/venue_data.js'])
 if len(product)!=28:raise RuntimeError('Unexpected product inventory')
 blobs={}
 for rel in product:
  blob=subprocess.check_output(['git','show',a.source_commit+':'+rel],cwd=REPO)
  if blob!=(REPO/rel).read_bytes():raise RuntimeError('Committed product dependency changed')
  blobs[rel]=blob
 os.umask(0o077);root=Path('/tmp')/('boat-permit-pg-'+secrets.token_hex(6));root.mkdir(mode=0o700);identity=(root.stat().st_dev,root.stat().st_ino)
 audit=Path('/home/miyazaki/boatrace-dashboard-validation')/(datetime.now(ZoneInfo('Asia/Tokyo')).strftime('%Y%m%dT%H%M%S+0900')+'-permit-cli-'+secrets.token_hex(3));audit.mkdir(mode=0o700)
 env={k:v for k,v in os.environ.items() if not k.startswith('PG') and k!='BOATRACE_DASHBOARD_SESSION'};env.update(PGHOST=str(root/'socket'),PGPORT='25489',PGUSER='fixture_admin',PGDATABASE='postgres',PGPASSFILE=str(root/'auth/unused'),PGCONNECT_TIMEOUT='3',PYTHONDONTWRITEBYTECODE='1')
 results=[];started=False;start_attempted=False
 def cmd(args,**kw):return subprocess.run(args,env=env,check=True,capture_output=True,timeout=kw.pop('timeout',30),**kw)
 def sql(text,db='postgres'):
  if db not in ('postgres','devdb','boatrace_analysis'):raise RuntimeError('Invalid private fixture DB')
  return cmd([str(PG/'psql'),'-X','-q','-w','-A','-t','-d',db,'-v','ON_ERROR_STOP=1'],input=text,text=True).stdout
 def record(name,passed,**kw):
  results.append({'name':name,'status':'PASS' if passed else 'FAIL',**kw});print(json.dumps(results[-1]),flush=True)
  if not passed:raise AssertionError(name)
 try:
  for name in ('socket','auth','release','legacy'):(root/name).mkdir(mode=0o700)
  test=socket.socket();test.bind(('127.0.0.1',25490));test.close()
  cmd([str(PG/'initdb'),'-D',str(root/'pgdata'),'-U','fixture_admin','--auth-local=trust','--auth-host=reject','--encoding=UTF8','--locale=C'],timeout=60)
  start_attempted=True;cmd([str(PG/'pg_ctl'),'-D',str(root/'pgdata'),'-l',str(root/'postgres.log'),'-o',"-c listen_addresses='' -c port=25489 -c unix_socket_directories="+str(root/'socket'),'-w','start']);started=True
  record('private_cluster_identity',sql("SELECT current_setting('data_directory'),current_setting('listen_addresses');").strip()==str(root/'pgdata')+'|')
  sql('CREATE DATABASE devdb;');sql('CREATE DATABASE boatrace_analysis;');sql('CREATE ROLE boatrace_dashboard_ro LOGIN; ALTER ROLE boatrace_dashboard_ro SET default_transaction_read_only=on; CREATE ROLE fixture_writer LOGIN;')
  spec=importlib.util.spec_from_file_location('old_pg_fixture',REPO/'analysis/dashboard/validation/pg_isolated_rehearsal.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
  for db,role,priv in [('devdb','boatrace_dashboard_ro','SELECT'),('boatrace_analysis','fixture_writer','SELECT,INSERT')]:sql(mod.DDL+'GRANT USAGE ON SCHEMA boat_race TO '+role+';GRANT '+priv+' ON ALL TABLES IN SCHEMA boat_race TO '+role+';',db)
  sql("INSERT INTO boat_race.race_master VALUES('20200101KRY01',NULL,'2020-01-01','人工',1); INSERT INTO boat_race.race_result_detail(race_code,lane_number,rank,entry_course) VALUES('20200101KRY01',1,'1',1),('20200101KRY01',2,NULL,2); INSERT INTO boat_race.race_payouts(race_code) VALUES('20200101KRY01');",'devdb')
  release=root/'release';(release/'source').mkdir(mode=0o700);(release/'metadata').mkdir(mode=0o700);entries={}
  for rel,data in blobs.items():
   p=release/'source'/rel;p.parent.mkdir(parents=True,exist_ok=True,mode=0o700);p.write_bytes(data);p.chmod(0o644);entries[rel]={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'mode':0o644}
  manifest={'commit':a.source_commit,'tree':subprocess.check_output(['git','rev-parse',a.source_commit+'^{tree}'],cwd=REPO,text=True).strip(),'product_files':entries};mf=release/'metadata/product-manifest.json';mf.write_text(json.dumps(manifest));mf.chmod(0o600)
  legacy=root/'legacy';legacy.chmod(0o755);(legacy/'analysis').mkdir(mode=0o700);old=legacy/'output/sync-trial';old.mkdir(parents=True,mode=0o700);(old/'daily-state').mkdir(mode=0o700)
  names=('dashboard_daily_sync.py','dashboard_sync_range.py','dashboard_sync.php','dashboard_sync_20261128.php','test_dashboard_pg_rollback.php')
  for name in names:(legacy/'analysis'/name).write_text('# inert legacy fixture')
  for name in ('dashboard-sync.lock','dashboard-sync-range.lock','daily-state/daily.lock'):(old/name).touch(mode=0o600)
  for name in ('key','pgpass','known_hosts'):(root/'auth'/name).write_text('');(root/'auth'/name).chmod(0o600)
  proxy=root/'auth/fixture-ssh.py';proxy.write_text(PROXY);proxy.chmod(0o700)
  template=json.loads((REPO/'config/dashboard_settings.example.json').read_text());template['analysis']={'socket_dir':str(root/'socket'),'port':25489,'database':'boatrace_analysis','user':'fixture_writer'};template['source']={'host':'127.0.0.1','port':25490,'database':'devdb','user':'boatrace_dashboard_ro','pgpass_file':str(root/'auth/pgpass')};template['ssh'].update(host='fixture.invalid',user='boatrace_sync_ssh',identity_file=str(root/'auth/key'),agent_socket=None,known_hosts_file=str(root/'auth/known_hosts'));template['executables']={k:str(Path(v).resolve()) for k,v in {'php':'/usr/bin/php','python':sys.executable,'ssh':str(proxy)}.items()}
  sequence=0
  def setup(case):
   runtime=root/('runtime-'+case);runtime.mkdir(mode=0o700)
   for name in ('data','output','reports','snapshots','logs','state','locks'):(runtime/name).mkdir(mode=0o700)
   (runtime/'snapshots/manifests').mkdir(mode=0o700);cfg=json.loads(json.dumps(template));cfg['runtime_root']=str(runtime);path=root/(case+'-settings.json');path.write_text(json.dumps(cfg));path.chmod(0o600);return cfg,path,runtime
  def permit(cfg,cp,mode='dry-run',result=None):
   nonlocal sequence
   sequence+=1;now=int(time.time());p={'format':'dashboard-execution-permit/v1','approval_id':format(sequence,'032x'),'mode':mode,'date':'2020-01-01','not_before':now-1,'expires_at':now+300,'release':{'root':str(release),'commit':manifest['commit'],'tree':manifest['tree'],'manifest_sha256':hashlib.sha256(mf.read_bytes()).hexdigest()},'config':{'path':str(cp),'sha256':hashlib.sha256(cp.read_bytes()).hexdigest()},'identity':{'analysis':cfg['analysis'],'source':{k:cfg['source'][k] for k in ('host','port','database','user')},'ssh':{k:cfg['ssh'][k] for k in ('host','user','remote_host','remote_port')}},'legacy':{'root':str(legacy),'files':{n:hashlib.sha256((legacy/'analysis'/n).read_bytes()).hexdigest() for n in names},'exclusive_manual_boundary':True},'snapshot':None,'manifest':None,'insert_counts':None}
   if mode=='apply':p.update(snapshot={'path':result['snapshot'],'sha256':result['sha256']},manifest={'path':result['manifest'],'sha256':result['manifest_sha256']},insert_counts={t:result['counts'][t]['insert'] for t in ('race_master','race_result_detail','race_payouts')})
   pp=root/('permit-'+str(sequence)+'.json');pp.write_text(json.dumps(p));pp.chmod(0o600);return pp
  def run(pp,ok=True):
   out=subprocess.run([sys.executable,'-B',str(release/'source/analysis/dashboard/dashboard_execution.py'),'--permit',str(pp)],env=env,capture_output=True,text=True,timeout=50)
   (audit/('run-'+pp.stem+'.json')).write_text(json.dumps({'exit':out.returncode,'stdout':out.stdout,'stderr':out.stderr},indent=2))
   if ok and out.returncode:raise RuntimeError('Full CLI stopped: '+out.stderr[-1500:])
   return json.loads(out.stdout) if out.returncode==0 else None,out.returncode
  cfg,cp,runtime=setup('normal');dry,rc=run(permit(cfg,cp));result=dry['result'];record('full_product_cli_dry_readonly',rc==0 and [result['counts'][t]['insert'] for t in ('race_master','race_result_detail','race_payouts')]==[1,2,1],ssh='local fixture proxy only')
  pp=permit(cfg,cp,'apply',result);done,rc=run(pp);record('full_product_cli_apply_private_fixture',rc==0 and done['status']=='sync_success' and sql('SELECT count(*) FROM boat_race.race_result_detail;','boatrace_analysis').strip()=='2')
  _,rc=run(pp,False);record('full_cli_consumed_apply_rejected',rc!=0)
  normal_product_receipt=root/'runtime-normal/state'/('receipt-'+done['result']['attempt_id']+'.json')
  for case,db,mutation,undo in [('source-change','devdb',"UPDATE boat_race.race_master SET stadium_name='changed';","UPDATE boat_race.race_master SET stadium_name='人工';"),('target-change','boatrace_analysis',"UPDATE boat_race.race_master SET stadium_name='changed';","UPDATE boat_race.race_master SET stadium_name='人工';")]:
   cfg,cp,runtime=setup(case);dry,_=run(permit(cfg,cp));pp=permit(cfg,cp,'apply',dry['result']);sql(mutation,db);_,rc=run(pp,False);record('full_cli_'+case+'_stops',rc!=0 and not list((runtime/'state').glob('receipt-*.json')));sql(undo,db)
  # Approved-policy path on artificial data; no real policy/key is provisioned.
  cfg,cp,policy_runtime=setup('policy');cfg['runtime_root']=str(policy_runtime);cp.write_text(json.dumps(cfg));cp.chmod(0o600)
  signing=root/'auth/acquisition-fixture';cmd(['ssh-keygen','-q','-t','ed25519','-N','','-f',str(signing)])
  allowed=root/'auth/allowed_signers';allowed.write_text('fixture-producer '+Path(str(signing)+'.pub').read_text());allowed.chmod(0o600)
  now=int(time.time());today=datetime.now(ZoneInfo('Asia/Tokyo')).date();from datetime import timedelta
  eventpath=root/'completion.json';signature=Path(str(eventpath)+'.sig')
  event={'format':'dashboard-acquisition-completion/v1','event_id':'c'*32,'producer':'pi815','source_host':'fixture.invalid','database':'devdb','run_day':str(today),'finished_at':now,'covers_through':str(today-timedelta(days=1)),'status':'success','exit_code':0,'tables':{t:'success' for t in ('race_master','race_result_detail','race_payouts')}}
  def sign_event():
   eventpath.write_text(json.dumps(event));eventpath.chmod(0o600);signature.unlink(missing_ok=True);cmd(['ssh-keygen','-Y','sign','-f',str(signing),'-n','dashboard-acquisition',str(eventpath)]);signature.chmod(0o600)
  sign_event();binding=json.loads(permit(cfg,cp).read_text());binding['legacy']['guarded_runtime_roots']=[str(root/'runtime-normal')]
  policy={k:binding[k] for k in ('release','config','identity','legacy')};policy.update(format='dashboard-continuous-policy/v1',policy_id='b'*32,not_before=now-5,expires_at=now+1800,actions=['audit','insert'],window={'audit_from':'2020-01-01','insert_from':'2020-01-01','through':'2020-01-01','bootstrap_through':'2020-01-01','lookback_days':30,'max_catchup_days':7,'max_scan_days':31,'max_insert_days':7,'max_rows_per_day':500,'max_rows_per_run':1000,'min_interval_seconds':.1,'completion_max_age_seconds':21600},bootstrap={'path':str(normal_product_receipt),'sha256':hashlib.sha256(normal_product_receipt.read_bytes()).hexdigest()},signer={'allowed_signers':str(allowed),'sha256':hashlib.sha256(allowed.read_bytes()).hexdigest(),'identity':'fixture-producer','namespace':'dashboard-acquisition','producer':'pi815','source_host':'fixture.invalid'})
  policypath=root/'approved-fixture-policy.json';policypath.write_text(json.dumps(policy));policypath.chmod(0o600)
  sql("INSERT INTO boat_race.race_result_detail(race_code,lane_number,rank,entry_course) VALUES('20200101KRY01',3,'3',3);",'devdb')
  policy_sequence=0
  def run_policy(mode,ok=True):
   nonlocal policy_sequence
   policy_sequence+=1
   args=[sys.executable,'-B',str(release/'source/analysis/dashboard/dashboard_daily_policy.py'),'--policy',str(policypath),'--completion',str(eventpath),'--signature',str(signature),mode];out=subprocess.run(args,env=env,capture_output=True,text=True,timeout=60)
   (audit/('policy-'+str(policy_sequence)+'-'+mode.strip('-')+'-'+event['event_id']+'.json')).write_text(json.dumps({'exit':out.returncode,'stdout':out.stdout,'stderr':out.stderr}))
   if ok and out.returncode:raise RuntimeError('Policy CLI stopped: '+out.stderr[-1200:])
   return json.loads(out.stdout) if out.returncode==0 else None,out.returncode
  audit_result,_=run_policy('--dry-run');record('policy_cli_signed_audit_9lock_readonly',audit_result['status']=='audit_pass' and sql('SELECT count(*) FROM boat_race.race_result_detail;','boatrace_analysis').strip()=='2')
  applied_policy,_=run_policy('--apply');record('policy_cli_late_detail_insert_private_fixture',applied_policy['status']=='reconciled' and sum(d['inserted'] for d in applied_policy['days'])==1 and sql('SELECT count(*) FROM boat_race.race_result_detail;','boatrace_analysis').strip()=='3')
  duplicate,_=run_policy('--apply');record('policy_cli_duplicate_completion_ignored',duplicate['status']=='duplicate_ignored')
  event.update(event_id='e'*32);sign_event();equal,_=run_policy('--apply');record('policy_cli_next_event_rechecks_equal_after_commit',equal['status']=='reconciled' and equal['analysis_ready'] is True and sum(d['inserted'] for d in equal['days'])==0)
  event.update(event_id='d'*32,status='failed',exit_code=1);sign_event();_,rc=run_policy('--apply',False);record('policy_cli_failed_acquisition_no_sync',rc!=0 and sql('SELECT count(*) FROM boat_race.race_result_detail;','boatrace_analysis').strip()=='3')
  # Through the real permit entry, hide the actual server COMMIT acknowledgement.
  sql('TRUNCATE boat_race.race_result_detail,boat_race.race_payouts,boat_race.race_master;','boatrace_analysis')
  with CommitLossRelay(root) as relay:
   cfg,cp,lost_runtime=setup('commit-loss');cfg['analysis']['socket_dir']=str(relay.directory);cp.write_text(json.dumps(cfg));cp.chmod(0o600)
   dry,_=run(permit(cfg,cp));pp=permit(cfg,cp,'apply',dry['result']);_,rc=run(pp,False)
   def table_values(db):
    return ''.join(sql('SELECT row_to_json(t)::text FROM (SELECT * FROM boat_race.'+t+' ORDER BY race_code'+(',lane_number' if t=='race_result_detail' else '')+')t;',db) for t in ('race_master','race_result_detail','race_payouts'))
   committed=table_values('devdb')==table_values('boatrace_analysis');pending=list((lost_runtime/'state').glob('attempt-*'));no_receipt=not list((lost_runtime/'state').glob('receipt-*'))
   record('permit_entry_real_commit_reply_loss_pending',rc!=0 and relay.dropped and committed and bool(pending) and no_receipt,committed_independently_confirmed=committed,simulated_adapter=False)
   before=relay.connections;_,rc=run(pp,False);record('permit_entry_unknown_commit_retry_no_connection',rc!=0 and relay.connections==before)
  shutil.copytree(lost_runtime,audit/'commit-loss-artificial-state')
  shutil.copytree(policy_runtime,audit/'policy-artificial-state')
  shutil.copytree(root/'runtime-normal',audit/'artificial-runtime')
  record('real_database_connections','fixture.invalid' in proxy.read_text(),scope='ALL data/DDL/DML confined to newly initialized cluster; no live SSH/DB/auth')
 except Exception as exc:
  results.append({'name':'exception','status':'FAIL','type':type(exc).__name__,'message':str(exc)[:1800]});raise
 finally:
  cleanup={'root':str(root),'stopped':False,'removed':False}
  if start_attempted:
   pidfile=root/'pgdata/postmaster.pid'
   if pidfile.exists():
    lines=pidfile.read_text().splitlines();pid=int(lines[0]);args=Path('/proc',str(pid),'cmdline').read_bytes().split(b'\0')
    if (root.stat().st_dev,root.stat().st_ino)!=identity or lines[1]!=str(root/'pgdata') or str(root/'pgdata').encode() not in args:raise RuntimeError('No cleanup: instance identity changed')
    cmd([str(PG/'pg_ctl'),'-D',str(root/'pgdata'),'-m','fast','-w','stop']);cleanup['stopped']=True
  if not start_attempted or cleanup['stopped']:
   assert root.parent==Path('/tmp') and root.name.startswith('boat-permit-pg-') and not root.is_symlink();shutil.rmtree(root);cleanup['removed']=True
  (audit/'results.json').write_text(json.dumps({'cases':results,'cleanup':cleanup,'source_commit':a.source_commit},indent=2))
  for p in audit.rglob('*'):
   if p.is_file():p.chmod(0o600)
  print(json.dumps({'evidence':str(audit),'tests':len(results),'passed':sum(x['status']=='PASS' for x in results),'cleanup':cleanup}),flush=True)
 return 0
if __name__=='__main__':raise SystemExit(main())
