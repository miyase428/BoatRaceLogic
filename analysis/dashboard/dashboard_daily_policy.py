#!/usr/bin/env python3
"""Explicit, disabled-until-approved daily reconciliation using bounded policies.
Signed acquisition success is required. No scheduler, SSH setup, UPDATE or DELETE.
"""
import argparse
from datetime import date, datetime, timedelta
import fcntl
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import time
from zoneinfo import ZoneInfo
import dashboard_execution as ex
from dashboard_files import PinnedFile, atomic_json, private_directory, secure_read, held_lock_fds

FORMAT='dashboard-continuous-policy/v1'
COMPLETION='dashboard-acquisition-completion/v1'
JST=ZoneInfo('Asia/Tokyo')


def validate_policy(path,*,now=None,code_root=None):
    pin=PinnedFile(path,private=True);p=ex.unique(pin.read_bytes());now=int(time.time()) if now is None else now
    ex.exact(p,('format','policy_id','not_before','expires_at','release','config','identity','legacy','actions','window','bootstrap','signer'))
    if p['format']!=FORMAT or not re.fullmatch('[a-f0-9]{32}',p['policy_id']):raise ValueError('No approved continuous policy')
    if any(type(p[k]) is not int for k in ('not_before','expires_at')) or not p['not_before']<=now<p['expires_at'] or not 0<p['expires_at']-p['not_before']<=31*86400:raise ValueError('Policy expired')
    if p['actions'] not in (['audit'],['audit','insert']):raise ValueError('Unsupported policy actions')
    cfg,paths=ex.validate_binding(p,code_root=code_root)
    w=p['window'];ex.exact(w,('audit_from','insert_from','through','bootstrap_through','lookback_days','max_catchup_days','max_scan_days','max_insert_days','max_rows_per_day','max_rows_per_run','min_interval_seconds','completion_max_age_seconds'))
    for k in ('audit_from','insert_from','through','bootstrap_through'):
        if date.fromisoformat(w[k]).isoformat()!=w[k]:raise ValueError('Bad policy date')
    if not w['audit_from']<=w['insert_from']<=w['through'] or w['bootstrap_through']>w['through']:raise ValueError('Invalid policy bounds')
    for k,limit in [('lookback_days',30),('max_catchup_days',31),('max_scan_days',62),('max_insert_days',7),('max_rows_per_day',20000),('max_rows_per_run',100000),('completion_max_age_seconds',86400)]:
        if type(w[k]) is not int or not 1<=w[k]<=limit:raise ValueError('Unsafe policy limit')
    if type(w['min_interval_seconds']) not in (int,float) or not .1<=w['min_interval_seconds']<=5:raise ValueError('No bounded source throttle')
    ex.exact(p['bootstrap'],('path','sha256'));boot=PinnedFile(p['bootstrap']['path'],private=True);b=ex.unique(boot.read_bytes())
    if boot.digest!=p['bootstrap']['sha256'] or b.get('event')!='sync_success' or b.get('verified') is not True or b.get('date')!=w['bootstrap_through']:raise ValueError('Invalid verified bootstrap receipt')
    signer=p['signer'];ex.exact(signer,('allowed_signers','sha256','identity','namespace','producer','source_host'))
    if signer['namespace']!='dashboard-acquisition' or not re.fullmatch('[A-Za-z0-9_.@-]{1,80}',signer['identity']) or not re.fullmatch('[A-Za-z0-9_-]{1,80}',signer['producer']):raise ValueError('Invalid acquisition signer')
    keyfile=PinnedFile(signer['allowed_signers'],private=True)
    if keyfile.digest!=signer['sha256'] or signer['source_host']!=cfg['ssh']['host']:raise ValueError('Acquisition trust changed')
    return pin,p,cfg,paths


@lru_cache(maxsize=64)
def signature_valid(raw,signature_path,signature_hash,key_path,key_hash,identity,namespace):
    # Inputs and key/signature hashes are revalidated by callers; cache only cryptographic work.
    verifier=Path('/usr/bin/ssh-keygen').resolve();st=verifier.stat()
    if st.st_uid!=0 or st.st_mode&0o022:raise ValueError('Unsafe signature verifier')
    z=subprocess.run([str(verifier),'-Y','verify','-f',key_path,'-I',identity,'-n',namespace,'-s',signature_path],input=raw,capture_output=True,timeout=5)
    return z.returncode==0


def verify_completion(p,event_path,signature_path,*,now=None):
    now=int(time.time()) if now is None else now;event=PinnedFile(event_path,private=True);signature=PinnedFile(signature_path,private=True);v=ex.unique(event.read_bytes());s=p['signer']
    if PinnedFile(s['allowed_signers'],private=True).digest!=s['sha256']:raise ValueError('Signer file changed')
    if not signature_valid(event.raw,str(signature.path),signature.digest,s['allowed_signers'],s['sha256'],s['identity'],s['namespace']):raise ValueError('Untrusted completion signature')
    ex.exact(v,('format','event_id','producer','source_host','database','run_day','finished_at','covers_through','status','exit_code','tables'))
    today=datetime.fromtimestamp(now,JST).date()
    if v['format']!=COMPLETION or not re.fullmatch('[a-f0-9]{32}',v['event_id']) or v['producer']!=s['producer'] or v['source_host']!=s['source_host'] or v['database']!=p['identity']['source']['database']:raise ValueError('Wrong acquisition identity')
    if v['status']!='success' or v['exit_code']!=0 or v['tables']!={t:'success' for t in ex.TABLES}:raise RuntimeError('Acquisition did not complete; no sync or analysis')
    if type(v['finished_at']) is not int or not 0<=now-v['finished_at']<=p['window']['completion_max_age_seconds'] or v['run_day']!=today.isoformat():raise ValueError('Stale acquisition completion')
    cover=date.fromisoformat(v['covers_through'])
    if cover.isoformat()!=v['covers_through'] or cover>=today:raise ValueError('Only completed past-day data allowed')
    return event,signature,v


def plan_days(p,event,*,today=None,reconciled=()):
    today=today or datetime.now(JST).date();w=p['window'];end=min(today-timedelta(days=1),date.fromisoformat(w['through']))
    if date.fromisoformat(event['covers_through'])<end:raise RuntimeError('Acquisition does not cover yesterday/policy end')
    cursor=date.fromisoformat(w['bootstrap_through']);done=set(reconciled)
    while (cursor+timedelta(days=1)).isoformat() in done:cursor+=timedelta(days=1)
    backlog_start=max(cursor+timedelta(days=1),date.fromisoformat(w['insert_from']))
    missing=(end-backlog_start).days+1 if backlog_start<=end else 0
    if missing>w['max_catchup_days']:raise RuntimeError('Backlog exceeds approved catchup; no silent large backfill')
    start=max(date.fromisoformat(w['audit_from']),end-timedelta(days=w['lookback_days']-1))
    days={start+timedelta(days=i) for i in range(max(0,(end-start).days+1))}
    days|={backlog_start+timedelta(days=i) for i in range(missing)}
    if len(days)>w['max_scan_days']:raise RuntimeError('Scan exceeds policy budget')
    return [{'date':d.isoformat(),'reason':'missing_or_unconfirmed' if d>=backlog_start else 'recent_reaudit'} for d in sorted(days)]


def verify_authority(permit,*,now=None,code_root=None):
    authority=permit['policy_authority'];ex.exact(authority,('policy','completion','signature','run_attempt'))
    for name in authority:
        ex.exact(authority[name],('path','sha256'))
        if PinnedFile(authority[name]['path'],private=True).digest!=authority[name]['sha256']:raise ValueError('Policy authority changed')
    _,p,_,paths=validate_policy(authority['policy']['path'],now=now,code_root=code_root)
    _,_,event=verify_completion(p,authority['completion']['path'],authority['signature']['path'],now=now)
    runpath=Path(authority['run_attempt']['path']);run=ex.unique(secure_read(runpath,private=True))
    if runpath.parent!=paths['state']/'policy-ledger' or not runpath.name.startswith('policy-attempt-') or run.get('policy_id')!=p['policy_id'] or run.get('completion_sha256')!=authority['completion']['sha256'] or run.get('supervisor_pid')!=os.getpid() or run.get('supervisor_start')!=ex.pid_start(os.getpid()):raise ValueError('Invalid policy supervisor binding')
    if permit['mode']=='apply' and run.get('mode')!='insert':raise ValueError('Audit run cannot authorize apply')
    if any(permit[k]!=p[k] for k in ('release','config','identity','legacy')):raise ValueError('Child escaped policy binding')
    if permit['not_before']<p['not_before'] or permit['expires_at']>p['expires_at'] or not p['window']['audit_from']<=permit['date']<=min(p['window']['through'],event['covers_through']):raise ValueError('Child escaped policy date/validity')
    if permit['mode']=='apply' and ('insert' not in p['actions'] or permit['date']<p['window']['insert_from'] or sum(permit['insert_counts'].values())>p['window']['max_rows_per_day']):raise ValueError('Unapproved insertion')


def issue_permit(policy_pin,p,event_pin,sig_pin,paths,day,mode,result=None,run_attempt=None):
    now=int(time.time());end=min(p['expires_at'],now+900)
    if end<=now:raise ValueError('Policy expired')
    data={'format':ex.FORMAT,'approval_id':secrets.token_hex(16),'mode':mode,'date':day,'not_before':max(p['not_before'],now-1),'expires_at':end,'release':p['release'],'config':p['config'],'identity':p['identity'],'legacy':p['legacy'],'snapshot':None,'manifest':None,'insert_counts':None,'policy_authority':{'policy':{'path':str(policy_pin.path),'sha256':policy_pin.digest},'completion':{'path':str(event_pin.path),'sha256':event_pin.digest},'signature':{'path':str(sig_pin.path),'sha256':sig_pin.digest},'run_attempt':{'path':str(run_attempt),'sha256':ex.digest(secure_read(run_attempt,private=True))}}}
    if mode=='apply':data.update(snapshot={'path':result['snapshot'],'sha256':result['sha256']},manifest={'path':result['manifest'],'sha256':result['manifest_sha256']},insert_counts={t:result['counts'][t]['insert'] for t in ex.TABLES})
    directory=paths['state']/'policy-permits';directory.mkdir(mode=0o700,exist_ok=True);private_directory(directory);path=directory/(data['approval_id']+'.json')
    if path.exists():raise ValueError('Permit collision')
    atomic_json(directory,path.name,data);return path


def classify(result):
    counts=result['counts']
    if any(v['changed'] or v['destination_only'] for v in counts.values()):raise RuntimeError('Changed/destination_only stops policy')
    if counts['race_master']['source']==0:return 'empty_unconfirmed'
    return 'needs_insert' if any(v['insert'] for v in counts.values()) else 'verified_equal'


def reconcile(days,policy,read,apply,record,*,write=False):
    scanned=[];w=policy['window']
    for item in days:
        result=read(item['date']);kind=classify(result);scanned.append((item['date'],result,kind));record(item['date'],'audit',kind,result)
        time.sleep(w['min_interval_seconds'])
    candidates=[(d,r) for d,r,k in scanned if k=='needs_insert']
    if any(d<w['insert_from'] or sum(v['insert'] for v in r['counts'].values())>w['max_rows_per_day'] for d,r in candidates):raise RuntimeError('Candidate outside approved insert scope/budget')
    if len(candidates)>w['max_insert_days'] or sum(v['insert'] for d,r in candidates for v in r['counts'].values())>w['max_rows_per_run']:raise RuntimeError('Run insert budget exceeded')
    outcomes=[]
    for day,result,kind in scanned:
        if write and kind=='needs_insert':
            committed=apply(day,result)
            if committed.get('status')!='sync_success':raise RuntimeError('Unverified per-day commit')
            record(day,'insert','reconciled',committed);outcomes.append({'date':day,'state':'reconciled','inserted':sum(v['insert'] for v in result['counts'].values())})
        else:
            state='reconciled_equal' if write and kind=='verified_equal' else kind
            record(day,'insert' if write else 'audit',state,result);outcomes.append({'date':day,'state':state,'inserted':0})
    return outcomes


def run_policy(policy_path,event_path,sig_path,*,write=False):
    policy_pin,p,cfg,paths=validate_policy(policy_path);event_pin,sig_pin,event=verify_completion(p,event_path,sig_path)
    if write and 'insert' not in p['actions']:raise ValueError('Audit policy cannot apply')
    ex.assert_all_clear(paths,ex.guarded_roots(p['legacy'],cfg));ledger=paths['state']/'policy-ledger';ledger.mkdir(mode=0o700,exist_ok=True);private_directory(ledger)
    fd=os.open(ledger,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);held_lock_fds.add(fd)
        mode='insert' if write else 'audit';key=event['event_id']+'-'+mode;receipt=ledger/('policy-receipt-'+key+'.json');attempt=ledger/('policy-attempt-'+key+'.json')
        for other in ledger.glob('policy-attempt-*.json'):
            done=ledger/other.name.replace('policy-attempt-','policy-receipt-',1)
            if not done.is_file():raise RuntimeError('Unresolved policy run; no automatic retry')
            old=ex.unique(secure_read(other,private=True));new=ex.unique(secure_read(done,private=True))
            if any(old.get(k)!=new.get(k) for k in ('policy_id','policy_sha256','completion_sha256','mode')) or new.get('status') not in ('audit_pass','reconciled'):raise RuntimeError('Invalid policy receipt')
        if receipt.exists():
            done=ex.unique(secure_read(receipt,private=True))
            if done['completion_sha256']!=event_pin.digest or done['policy_sha256']!=policy_pin.digest:raise RuntimeError('Duplicate completion ID with different content/policy')
            return {'status':'duplicate_ignored','mode':mode,'event_id':event['event_id'],'analysis_ready':False}
        reconciled=[]
        for f in ledger.glob('policy-day-*.json'):
            d=ex.unique(secure_read(f,private=True))
            if d['mode']=='insert' and d['state'] in ('reconciled','reconciled_equal'):
                result=d['result']
                if d['state']=='reconciled':
                    product_receipt=ex.unique(secure_read(paths['state']/('receipt-'+result['attempt_id']+'.json'),private=True))
                    if product_receipt.get('event')!='sync_success' or product_receipt.get('verified') is not True or product_receipt.get('date')!=d['date']:raise RuntimeError('Day receipt does not verify a commit')
                else:
                    snap=PinnedFile(result['snapshot'],private=True);data=ex.unique(snap.read_bytes())
                    if snap.digest!=result['sha256'] or data['tables']!=data['destination_tables'] or not data['tables']['race_master'] or classify(result)!='verified_equal':raise RuntimeError('Day equality evidence invalid')
                reconciled.append(d['date'])
        days=plan_days(p,event,reconciled=reconciled)
        base={'policy_id':p['policy_id'],'policy_sha256':policy_pin.digest,'completion_sha256':event_pin.digest,'mode':mode,'event_id':event['event_id'],'started_at':int(time.time()),'supervisor_pid':os.getpid(),'supervisor_start':ex.pid_start(os.getpid())}
        if attempt.exists():raise RuntimeError('Policy attempt already exists')
        atomic_json(ledger,attempt.name,base)
        def check():
            policy_pin.read_bytes();event_pin.read_bytes();sig_pin.read_bytes();validate_policy(policy_path);verify_completion(p,event_path,sig_path)
        def read(day):
            check();permission=issue_permit(policy_pin,p,event_pin,sig_pin,paths,day,'dry-run',run_attempt=attempt);out=ex.execute(permission);check();return out['result']
        def apply(day,result):
            check();permission=issue_permit(policy_pin,p,event_pin,sig_pin,paths,day,'apply',result,run_attempt=attempt);out=ex.execute(permission);check();return out['result']
        sequence=0
        def record(day,record_mode,state,result):
            nonlocal sequence
            sequence+=1;atomic_json(ledger,'policy-day-'+day+'-'+key+'-'+str(sequence)+'.json',{'date':day,'mode':record_mode,'state':state,'event_id':event['event_id'],'policy_id':p['policy_id'],'result':result})
        outcomes=reconcile(days,p,read,apply,record,write=write);check();done={**base,'status':'reconciled' if write else 'audit_pass','finished_at':int(time.time()),'days':outcomes,'analysis_ready':write and all(x['state'] in ('reconciled','reconciled_equal') for x in outcomes)};ex.finalize_execution(ledger,receipt.name,done);return done
    except Exception as exc:
        if 'attempt' in locals() and attempt.is_file():
            failure=attempt.name.replace('policy-attempt-','policy-failure-',1)
            if not (ledger/failure).exists():atomic_json(ledger,failure,{'status':'stopped_pending_review','reason':type(exc).__name__,'failed_at':int(time.time())})
        raise
    finally:held_lock_fds.discard(fd);os.close(fd)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--policy',required=True);parser.add_argument('--completion',required=True);parser.add_argument('--signature',required=True);mode=parser.add_mutually_exclusive_group(required=True);mode.add_argument('--dry-run',action='store_true');mode.add_argument('--apply',action='store_true');a=parser.parse_args()
    try:print(json.dumps(run_policy(a.policy,a.completion,a.signature,write=a.apply),ensure_ascii=False));return 0
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,subprocess.TimeoutExpired) as exc:
        print(json.dumps({'status':'stopped','reason':type(exc).__name__,'message':str(exc)}),file=__import__('sys').stderr);return 1
if __name__=='__main__':raise SystemExit(main())
