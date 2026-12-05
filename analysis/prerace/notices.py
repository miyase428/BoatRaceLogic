"""Signed latest-attempt verifier; transport and real signer setup are external."""
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from analysis.prerace.term_contract import TermError,canonical,read_json,instant,day,JST


@dataclass(frozen=True)
class VerifiedNotice:
    state:str
    event_id:str
    scope:dict
    source_snapshot_id:str
    package_sha256:str
    producer:str
    sequence:int
    fixture:bool


def _signature(payload,signature_path,allowed_signers,identity,namespace,raw=None):
    # Trusted OS binary, no shell, SSH transport or password material.
    binary=Path('/usr/bin/ssh-keygen');st=binary.stat()
    if st.st_uid!=0 or st.st_mode&0o022:raise TermError('UNSAFE_SIGNATURE_BINARY')
    result=subprocess.run([str(binary),'-Y','verify','-f',str(allowed_signers),'-I',identity,'-n',namespace,'-s',str(signature_path)],input=canonical(payload)if raw is None else raw,capture_output=True,timeout=5)
    if result.returncode:raise TermError('SIGNATURE_MISMATCH')


def _verify_latest(index,event,*,index_signature,event_signature,trust,now=None,last_sequence=-1,event_bytes=None,index_bytes=None,allow_failed=False):
    expected={'format','producer','epoch','sequence','event_id','event_sha256','issued_at','expires_at','state','scope','source_snapshot_id','package_sha256','fixture'}
    if not isinstance(index,dict)or set(index)!=expected or index['format']!='boatrace-latest-acquisition/v2':raise TermError('LATEST_INDEX_FORMAT')
    if set(trust)!={'producer','epoch','identity','allowed_signers','allowed_signers_sha256','fixture','max_age_seconds'}:raise TermError('EXPLICIT_NOTICE_TRUST_REQUIRED')
    if hashlib.sha256(Path(trust['allowed_signers']).read_bytes()).hexdigest()!=trust['allowed_signers_sha256']:raise TermError('SIGNER_TRUST_CHANGED')
    if index['producer']!=trust['producer']or index['epoch']!=trust['epoch']or index['fixture'] is not trust['fixture']:raise TermError('NOTICE_PRODUCER_OR_EPOCH')
    for raw,obj in [(index_bytes,index),(event_bytes,event)]:
        if raw is not None and (len(raw)>16*1024*1024 or json.loads(raw)!=obj):raise TermError('SIGNED_BYTES_OBJECT_MISMATCH')
    _signature(index,index_signature,trust['allowed_signers'],trust['identity'],'boatrace-acquisition-state',index_bytes)
    now=now or datetime.now(JST);issued=instant(index['issued_at']);expires=instant(index['expires_at'])
    if not issued<=now<expires or (now-issued).total_seconds()>trust['max_age_seconds']or not 0<(expires-issued).total_seconds()<=trust['max_age_seconds']:raise TermError('STALE_LATEST_INDEX')
    if type(index['sequence'])is not int or index['sequence']<last_sequence or index['sequence']<0:raise TermError('REPLAYED_LATEST_SEQUENCE')
    if index['event_sha256']!=hashlib.sha256(canonical(event)if event_bytes is None else event_bytes).hexdigest():raise TermError('EVENT_INDEX_HASH')
    if not isinstance(event,dict)or event.get('format')not in ('boatrace-acquisition-state/v2','dashboard-acquisition-completion/v1'):raise TermError('EVENT_FORMAT')
    if event['format']=='dashboard-acquisition-completion/v1':
        # Compatibility is verification-only; STEP7-A implementation/format is unchanged.
        _signature(event,event_signature,trust['allowed_signers'],trust['identity'],'dashboard-acquisition',event_bytes)
        ok=event.get('status')=='success'and event.get('exit_code')==0 and event.get('tables')=={t:'success'for t in ('race_master','race_result_detail','race_payouts')}
        state='historical_results_ready'if ok else 'failed'
        scope={'from':event.get('covers_through'),'to':event.get('covers_through')}
        if state!=index['state']or scope!=index['scope']or event.get('event_id')!=index['event_id']or event.get('producer')!=index['producer']:raise TermError('LEGACY_EVENT_BINDING')
        if day(scope['to'])>=now.astimezone(JST).date():raise TermError('HISTORICAL_NOTICE_TODAY')
        if type(event.get('finished_at'))is not int or not 0<=now.timestamp()-event['finished_at']<=trust['max_age_seconds']:raise TermError('STALE_LEGACY_EVENT')
        if not ok and not allow_failed:raise TermError('LATEST_ATTEMPT_FAILED')
    else:
        _signature(event,event_signature,trust['allowed_signers'],trust['identity'],'boatrace-acquisition-state',event_bytes)
        fields={'format','producer','epoch','sequence','event_id','state','scope','source_snapshot_id','package_sha256','finished_at','fixture'}
        if set(event)!=fields or any(event[k]!=index[k]for k in fields-{'format','finished_at'}):raise TermError('LATEST_EVENT_BINDING')
        finished=instant(event['finished_at'])
        if not finished<=issued or (now-finished).total_seconds()>trust['max_age_seconds']:raise TermError('STALE_EVENT')
        state=event['state'];scope=event['scope']
        if state not in ('historical_results_ready','prediction_inputs_ready','failed'):raise TermError('NOTICE_STATE')
        if state=='failed'and not allow_failed:raise TermError('LATEST_ATTEMPT_FAILED')
        if day(scope['from'])>day(scope['to']):raise TermError('NOTICE_SCOPE')
        if state=='historical_results_ready'and day(scope['to'])>=now.astimezone(JST).date():raise TermError('HISTORICAL_NOTICE_TODAY')
    if not re.fullmatch('[a-f0-9]{32}',index['event_id'])or not re.fullmatch('[a-f0-9]{64}',index['package_sha256']):raise TermError('NOTICE_IDENTIFIER')
    return VerifiedNotice(state,index['event_id'],scope,index['source_snapshot_id'],index['package_sha256'],index['producer'],index['sequence'],index['fixture'])


def verify_latest(*args,**kwargs):
    return _verify_latest(*args,**kwargs)


class NoticeJournal:
    """Durable authenticated high-water mark, including failed latest attempts."""
    def __init__(self,root):
        from analysis.prerace.generation_store import private
        self.root=private(root)
    def observe(self,index,event,**kwargs):
        import fcntl
        from analysis.prerace.generation_store import write_new
        fd=os.open(self.root/'notice.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            records=[read_json(p)for p in self.root.glob('notice-*.json')]
            old=[x for x in records if x['producer']==index.get('producer')and x['epoch']==index.get('epoch')]
            last=max((x['sequence']for x in old),default=-1)
            notice=_verify_latest(index,event,last_sequence=last,allow_failed=True,**kwargs)
            record={'producer':index['producer'],'epoch':index['epoch'],'sequence':notice.sequence,'index_sha256':hashlib.sha256(canonical(index)).hexdigest(),'state':notice.state,'fixture':notice.fixture}
            same=[x for x in old if x['sequence']==notice.sequence]
            if same and same!=[record]:raise TermError('NOTICE_SEQUENCE_REUSED')
            if not same:write_new(self.root/('notice-'+hashlib.sha256(canonical(record)).hexdigest()+'.json'),record)
            if notice.state=='failed':raise TermError('LATEST_ATTEMPT_FAILED')
            return notice
        finally:os.close(fd)
    def assert_clear(self):
        records=[read_json(p)for p in self.root.glob('notice-*.json')];groups={}
        for x in records:
            key=(x['producer'],x['epoch'])
            if key not in groups or groups[key]['sequence']<x['sequence']:groups[key]=x
        if any(x['state']=='failed'for x in groups.values()):raise TermError('LATEST_ATTEMPT_FAILED')
