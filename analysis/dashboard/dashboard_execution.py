#!/usr/bin/env python3
"""Single-use, single-day execution supervisor. No permit means no execution.
This is an operational approval boundary, not protection from arbitrary same-UID code.
"""
import argparse
import contextlib
from datetime import date, datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import sys
import time
from zoneinfo import ZoneInfo
from dashboard_runtime import configure, assert_clear, assert_live_profile
from dashboard_files import PinnedFile, secure_read, private_directory, atomic_json, entry_lock, held_lock_fds, _chain, _check_chain
from dashboard_process import run_owned
from dashboard_transition_check import observe

CODE_ROOT=Path(__file__).resolve().parents[2]
TABLES=('race_master','race_result_detail','race_payouts')
LEGACY_ENTRIES=('dashboard_daily_sync.py','dashboard_sync_range.py','dashboard_sync.php','dashboard_sync_20261128.php','test_dashboard_pg_rollback.php')
FORMAT='dashboard-execution-permit/v1'


def digest(raw):return hashlib.sha256(raw).hexdigest()
def unique(raw):
    def pairs(items):
        out={}
        for k,v in items:
            if k in out:raise ValueError('Duplicate JSON key')
            out[k]=v
        return out
    return json.loads(raw,object_pairs_hook=pairs)

def exact(obj,keys):
    if not isinstance(obj,dict) or set(obj)!=set(keys):raise ValueError('Invalid permit structure')

def identities(cfg):
    return {'analysis':cfg['analysis'],
            'source':{k:cfg['source'][k] for k in ('host','port','database','user')},
            'ssh':{k:cfg['ssh'][k] for k in ('host','user','remote_host','remote_port')}}

def guarded_roots(legacy,cfg,*,code_root=None):
    roots=legacy.get('guarded_runtime_roots',[])
    if not isinstance(roots,list) or len(roots)>4 or roots!=sorted(set(roots)):raise ValueError('Invalid guarded runtime roots')
    from dashboard_settings import _path
    for raw in roots:
        root=_path(raw);private_directory(root)
        if root==Path(cfg['runtime_root']) or root==(CODE_ROOT if code_root is None else Path(code_root)):raise ValueError('Overlapping guarded root')
        for name in ('state','locks'):private_directory(root/name)
        registry=unique(secure_read(root/'locks/.lock-identities.json',private=True))
        if set(registry)!={'daily','range','single'}:raise ValueError('Guarded root locks must already be registered')
    return [Path(x) for x in roots]


def assert_all_clear(paths,roots,allowed_policy_attempt=None):
    assert_execution_clear(paths,allowed_policy_attempt=allowed_policy_attempt)
    for root in roots:assert_execution_clear({'state':root/'state'})


def validate_binding(p,*,code_root=None):
    exact(p['release'],('root','commit','tree','manifest_sha256'));exact(p['config'],('path','sha256'))
    root=Path(p['release']['root']);private_directory(root)
    if root/'source'!=(CODE_ROOT if code_root is None else Path(code_root)):raise ValueError('Wrong release executable')
    manifest=PinnedFile(root/'metadata/product-manifest.json',private=True);m=unique(manifest.read_bytes())
    if manifest.digest!=p['release']['manifest_sha256'] or any(m.get(k)!=p['release'][k] for k in ('commit','tree')):raise ValueError('Release mismatch')
    if not re.fullmatch('[a-f0-9]{40}',p['release']['commit']) or not re.fullmatch('[a-f0-9]{40}',p['release']['tree']):raise ValueError('Invalid release identifiers')
    actual={str(f.relative_to(root/'source')) for f in (root/'source').rglob('*') if f.is_file() or f.is_symlink()}
    if actual!=set(m['product_files']):raise ValueError('Product inventory mismatch')
    for rel,expected in m['product_files'].items():
        if Path(rel).is_absolute() or '..' in Path(rel).parts:raise ValueError('Unsafe product path')
        f=root/'source'/rel;raw=secure_read(f);mode=expected['mode'];mode=int(mode,8) if isinstance(mode,str) else mode
        if digest(raw)!=expected['sha256'] or len(raw)!=expected['bytes'] or stat.S_IMODE(f.stat().st_mode)!=mode:raise ValueError('Product file changed')
    cfgpin=PinnedFile(p['config']['path'],private=True)
    if cfgpin.digest!=p['config']['sha256']:raise ValueError('Config mismatch')
    cfg,paths,_=configure(p['config']['path'],expected_digest=cfgpin.digest);assert_live_profile(cfg)
    if identities(cfg)!=p['identity']:raise ValueError('Connection identity mismatch')
    exact(p['legacy'],('root','files','exclusive_manual_boundary')+ (('guarded_runtime_roots',) if 'guarded_runtime_roots' in p['legacy'] else ()))
    guarded_roots(p['legacy'],cfg,code_root=code_root)
    if p['legacy']['exclusive_manual_boundary'] is not True or set(p['legacy']['files'])!=set(LEGACY_ENTRIES):raise ValueError('Legacy launch boundary not acknowledged')
    legacy=Path(p['legacy']['root'])
    with _chain(legacy/'anchor') as (_,fd,names):
        st=os.fstat(fd);_check_chain(names)
        if st.st_uid!=os.getuid() or not stat.S_ISDIR(st.st_mode) or st.st_mode&0o022:raise ValueError('Unsafe legacy root')
    for name,h in p['legacy']['files'].items():
        if digest(secure_read(legacy/'analysis'/name))!=h:raise ValueError('Legacy entry changed')
    return cfg,paths


def validate_permit(path,*,now=None,code_root=None):
    pin=PinnedFile(path,private=True);p=unique(pin.read_bytes());now=int(time.time()) if now is None else now
    exact(p,('format','approval_id','mode','date','not_before','expires_at','release','config','identity','legacy','snapshot','manifest','insert_counts')+ (('policy_authority',) if 'policy_authority' in p else ()))
    if p['format']!=FORMAT or not re.fullmatch('[a-f0-9]{32}',p['approval_id']) or p['mode'] not in ('dry-run','apply'):raise ValueError('Invalid approval')
    if any(type(p[k]) is not int for k in ('not_before','expires_at')) or not p['not_before']<=now<p['expires_at'] or not 0<p['expires_at']-p['not_before']<=3600:raise ValueError('Expired or invalid approval')
    day=date.fromisoformat(p['date']);today=datetime.fromtimestamp(now,ZoneInfo('Asia/Tokyo')).date()
    if day.isoformat()!=p['date'] or day>=today:raise ValueError('Only a past single day is allowed')
    cfg,paths=validate_binding(p,code_root=code_root)
    if p['mode']=='dry-run':
        if any(p[k] is not None for k in ('snapshot','manifest','insert_counts')):raise ValueError('Dry-run cannot authorize apply')
    else:
        for k in ('snapshot','manifest'):exact(p[k],('path','sha256'))
        snapshot=PinnedFile(p['snapshot']['path'],private=True);approval=PinnedFile(p['manifest']['path'],private=True)
        if snapshot.digest!=p['snapshot']['sha256'] or approval.digest!=p['manifest']['sha256']:raise ValueError('Snapshot/manifest changed')
        sp=snapshot.path;mp=approval.path
        if sp.name!='snapshot.json' or sp.parent.parent!=paths['snapshots'] or not sp.parent.name.startswith('prepare-') or mp.parent!=paths['manifests']:raise ValueError('Invalid approval paths')
        snap=unique(snapshot.read_bytes());am=unique(approval.read_bytes())
        if snap.get('date')!=p['date'] or snap.get('provisional',False) or am.get('format')!='dashboard-sync-range/v1' or set(am.get('days',{}))!={p['date']}:raise ValueError('Unapproved day/range')
        item=am['days'][p['date']]
        if item.get('snapshot')!=str(sp) or item.get('sha256')!=snapshot.digest:raise ValueError('Approval item mismatch')
        exact(p['insert_counts'],TABLES)
        if any(type(p['insert_counts'][t]) is not int or p['insert_counts'][t]<0 for t in TABLES):raise ValueError('Invalid insert counts')
        if snap.get('source')!={'db':cfg['source']['database'],'usr':cfg['source']['user'],'ro':'on'} or snap.get('destination_database')!=cfg['analysis']['database']:raise ValueError('Snapshot identity mismatch')
        for t in TABLES:
            counts=snap['counts'][t]
            if counts['changed'] or counts['destination_only'] or counts['insert']!=p['insert_counts'][t]:raise ValueError('Conflicting snapshot')
    if 'policy_authority' in p:
        from dashboard_daily_policy import verify_authority
        verify_authority(p,now=now,code_root=code_root)
    return pin,p,cfg,paths


def assert_legacy_clear(legacy):
    old=Path(legacy)/'output/sync-trial'
    for path in old.rglob('*'):
        if path.is_symlink() or (path.is_file() and path.name.startswith(('commit-pending-','attempt-','.incomplete-'))):raise RuntimeError('Legacy unresolved or unsafe state')
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit():continue
        try:args=(proc/'cmdline').read_bytes().split(b'\0')
        except OSError:continue
        if any(str(Path(legacy)/'analysis'/name).encode() in args for name in LEGACY_ENTRIES):raise RuntimeError('Legacy entry is running')


def verify_fresh(permit,result):
    fresh=PinnedFile(result['snapshot'],private=True)
    if fresh.digest!=permit['snapshot']['sha256'] or {t:result['counts'][t]['insert'] for t in TABLES}!=permit['insert_counts']:raise RuntimeError('Source/target changed after approval')


def assert_execution_clear(paths,allowed_policy_attempt=None):
    assert_clear(paths)
    for path in paths['state'].glob('execution-attempt-*.json'):
        started=unique(secure_read(path,private=True));rid=started['approval_id'];done=paths['state']/('execution-receipt-'+rid+'.json')
        if not done.is_file():raise RuntimeError('Unresolved execution; no automatic retry')
        receipt=unique(secure_read(done,private=True))
        if receipt.get('approval_id')!=rid or receipt.get('permit_sha256')!=started['permit_sha256'] or receipt.get('status') not in ('dry_run_pass','sync_success'):raise RuntimeError('Invalid execution receipt')
    if list(paths['state'].glob('execution-session-*.json')):raise RuntimeError('Stale active session requires review')
    ledger=paths['state']/'policy-ledger'
    if ledger.exists():
        private_directory(ledger)
        for attempt in ledger.glob('policy-attempt-*.json'):
            receipt=ledger/attempt.name.replace('policy-attempt-','policy-receipt-',1)
            if attempt==allowed_policy_attempt and not receipt.exists():
                identity=(ledger.stat().st_dev,ledger.stat().st_ino)
                if not any((os.fstat(fd).st_dev,os.fstat(fd).st_ino)==identity for fd in held_lock_fds):raise RuntimeError('Policy parent lock is not held')
                continue
            if not receipt.is_file():raise RuntimeError('Unresolved policy run; no automatic retry')
            started=unique(secure_read(attempt,private=True));done=unique(secure_read(receipt,private=True))
            if any(started.get(k)!=done.get(k) for k in ('policy_id','policy_sha256','completion_sha256','mode')) or done.get('status') not in ('audit_pass','reconciled'):raise RuntimeError('Invalid policy completion')
        for receipt in ledger.glob('policy-receipt-*.json'):
            if not (ledger/receipt.name.replace('policy-receipt-','policy-attempt-',1)).is_file():raise RuntimeError('Orphan policy receipt')



@contextlib.contextmanager
def fence(legacy,paths,guarded=()):
    with contextlib.ExitStack() as stack:
        old=Path(legacy)/'output/sync-trial';records=[]
        # Existing old order is daily -> range -> single. Never create/chmod legacy files.
        for rel in ('daily-state/daily.lock','dashboard-sync-range.lock','dashboard-sync.lock'):
            path=old/rel
            _,_,parents=stack.enter_context(_chain(path));_check_chain(parents)
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW);stack.callback(os.close,fd)
            before=os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or before.st_uid!=os.getuid() or stat.S_IMODE(before.st_mode)!=0o600:raise ValueError('Unsafe legacy lock')
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);held_lock_fds.add(fd);stack.callback(held_lock_fds.discard,fd)
            records.append((path,fd,(before.st_dev,before.st_ino),parents))
        newchecks=[stack.enter_context(entry_lock(paths['locks'],kind)) for kind in ('daily','range','single')]
        newids=unique(secure_read(paths['locks']/'.lock-identities.json',private=True))
        extra_ids=[]
        for root in guarded:
            lockdir=Path(root)/'locks'
            registered=unique(secure_read(lockdir/'.lock-identities.json',private=True))
            if set(registered)!={'daily','range','single'}:raise ValueError('Missing prior lock registration')
            for kind in ('daily','range','single'):newchecks.append(stack.enter_context(entry_lock(lockdir,kind)))
            extra_ids.append((lockdir,registered))
        def check():
            for path,fd,identity,parents in records:
                _check_chain(parents)
                a=os.fstat(fd);b=os.stat(path,follow_symlinks=False)
                if (a.st_dev,a.st_ino)!=identity or (b.st_dev,b.st_ino)!=identity or not stat.S_ISREG(b.st_mode):raise RuntimeError('Legacy lock replaced')
            for fn in newchecks:fn()
            if unique(secure_read(paths['locks']/'.lock-identities.json',private=True))!=newids:raise RuntimeError('New lock registry changed')
            for lockdir,ids in extra_ids:
                if unique(secure_read(lockdir/'.lock-identities.json',private=True))!=ids:raise RuntimeError('Prior lock registry changed')
        check()
        locks=[{'path':str(path),'dev':identity[0],'ino':identity[1]} for path,fd,identity,parents in records]
        locks += [{'path':str(paths['locks']/kind),'dev':identity[0],'ino':identity[1]} for kind,identity in newids.items()]
        for lockdir,ids in extra_ids:
            locks += [{'path':str(lockdir/k),'dev':v[0],'ino':v[1]} for k,v in ids.items()]
        yield check,locks


def finalize_execution(state,name,receipt):
    try:atomic_json(state,name,receipt)
    except BaseException:
        path=state/name
        if path.exists():
            os.replace(path,state/('execution-incomplete-'+name))
            fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
        raise


def pid_start(pid):
    s=Path('/proc',str(pid),'stat').read_text();return s[s.rfind(')')+2:].split()[19]


def execute(permit_path):
    pin,p,cfg,paths=validate_permit(permit_path);roots=guarded_roots(p['legacy'],cfg);allowed=Path(p['policy_authority']['run_attempt']['path']) if 'policy_authority' in p else None;assert_all_clear(paths,roots,allowed)
    # Observation checks state only; locks below supply continuous exclusion for cooperating writers.
    observed=observe(p['legacy']['root'],cfg['runtime_root'])
    if observed['issues']:raise RuntimeError('Legacy/new transition blocked')
    with fence(p['legacy']['root'],paths,roots) as (lockcheck,locks):
        assert_all_clear(paths,roots,allowed);assert_legacy_clear(p['legacy']['root'])
        aid=p['approval_id'];attempt=paths['state']/('execution-attempt-'+aid+'.json')
        if attempt.exists() or (paths['state']/('execution-receipt-'+aid+'.json')).exists():raise RuntimeError('Approval already used')
        # O_EXCL claim is durable BEFORE any SSH/DB action. Never clear on failure.
        raw=(json.dumps({'approval_id':aid,'permit_sha256':pin.digest,'date':p['date'],'mode':p['mode'],'started_at':int(time.time())})+'\n').encode()
        fd=os.open(attempt,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
        d=os.open(paths['state'],os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(d)
        finally:os.close(d)
        lease=paths['state']/('execution-session-'+aid+'.json')
        session={'approval_id':aid,'permit_path':str(pin.path),'permit_sha256':pin.digest,'supervisor_pid':os.getpid(),'supervisor_start':pid_start(os.getpid()),'locks':locks,'phase':'dry-run' if p['mode']=='dry-run' else 'apply-recheck'}
        atomic_json(paths['state'],lease.name,session)
        previous=os.environ.get('BOATRACE_DASHBOARD_SESSION');os.environ['BOATRACE_DASHBOARD_SESSION']=str(lease)
        def checkpoint():
            lockcheck();assert_legacy_clear(p['legacy']['root']);pin.read_bytes();validate_permit(permit_path)
        def invoke(mode):
            checkpoint()
            command=[cfg['executables']['php'],str(CODE_ROOT/'analysis/dashboard/dashboard_sync.php'),'--config',p['config']['path'],'--config-sha256',p['config']['sha256'],'--date',p['date'],'--'+mode]
            if mode=='apply':command+=['--snapshot',p['snapshot']['path'],'--sha256',p['snapshot']['sha256'],'--manifest',p['manifest']['path'],'--manifest-sha256',p['manifest']['sha256']]
            rc,out,err=run_owned(command,cfg['timeouts']['child_seconds']+10,python=cfg['executables']['python'],checkpoint=checkpoint)
            checkpoint()
            if rc:raise RuntimeError('Authorized child stopped; inspect state; no retry')
            result=unique(out)
            if result.get('date')!=p['date'] or result.get('status')!=('sync_success' if mode=='apply' else 'dry_run_pass'):raise RuntimeError('Unexpected child result')
            return result
        old_handlers={}
        def interrupted(sig,frame):raise InterruptedError('Execution interrupted')
        for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):old_handlers[sig]=signal.signal(sig,interrupted)
        try:
            result=invoke('dry-run')
            if p['mode']=='apply':
                verify_fresh(p,result)
                session['phase']='apply';atomic_json(paths['state'],lease.name,session);result=invoke('apply')
            else:
                approval={'format':'dashboard-sync-range/v1','days':{p['date']:{'snapshot':result['snapshot'],'sha256':result['sha256'],'counts':result['counts']}}}
                name='single-plan-'+aid+'.json';atomic_json(paths['manifests'],name,approval)
                result.update(manifest=str(paths['manifests']/name),manifest_sha256=digest(secure_read(paths['manifests']/name,private=True)))
            checkpoint()
            receipt={'approval_id':aid,'permit_sha256':pin.digest,'mode':p['mode'],'status':result['status'],'date':p['date'],'result':result,'finished_at':int(time.time())}
            finalize_execution(paths['state'],'execution-receipt-'+aid+'.json',receipt)
            return receipt
        finally:
            # Owned subprocess tree has been reaped by run_owned before this lock/session release.
            if previous is None:os.environ.pop('BOATRACE_DASHBOARD_SESSION',None)
            else:os.environ['BOATRACE_DASHBOARD_SESSION']=previous
            if lease.exists():lease.unlink();d=os.open(paths['state'],os.O_RDONLY|os.O_DIRECTORY);os.fsync(d);os.close(d)
            for sig,handler in old_handlers.items():signal.signal(sig,handler)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--permit',required=True);a=parser.parse_args()
    try:print(json.dumps(execute(a.permit),ensure_ascii=False));return 0
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,InterruptedError) as exc:
        print(json.dumps({'status':'stopped','reason':type(exc).__name__,'message':str(exc)}),file=sys.stderr);return 1
if __name__=='__main__':raise SystemExit(main())
