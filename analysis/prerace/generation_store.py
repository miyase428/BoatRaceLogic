"""Append-only file generations. No real-table writer and no auto recovery."""
import fcntl
import json
import os
from pathlib import Path
import secrets
import shutil
import stat
from analysis.prerace.term_contract import canonical,digest,read_json,TermError
from analysis.prerace.snapshot_contract import validate_package,history_diff


def private(path):
    p=Path(path)
    if p.is_symlink()or not p.is_dir()or p.stat().st_uid!=os.getuid()or stat.S_IMODE(p.stat().st_mode)!=0o700:raise TermError('PRIVATE_STORE_REQUIRED')
    return p


def write_new(path,value):
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb')as f:f.write(canonical(value));f.flush();os.fsync(f.fileno())
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY);os.fsync(fd);os.close(fd)


class GenerationStore:
    def __init__(self,root):
        self.root=private(root)
        resolved=self.root.resolve()
        protected=[Path(__file__).resolve().parents[2],Path.home()/'boatrace-dashboard',Path.home()/'boatrace-dashboard-releases',Path.home()/'boatrace-dashboard-backups']
        if any(resolved==x or x in resolved.parents for x in protected):raise TermError('DEDICATED_INPUT_STORE_REQUIRED')
        for name in ('attempts','receipts','generations','staging','resolutions','notices','rejects'):
            (self.root/name).mkdir(mode=0o700,exist_ok=True);private(self.root/name)
        self.lock=self.root/'generation.lock'
        fd=os.open(self.lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600);os.close(fd)
    def pending(self):
        return [p.name for p in (self.root/'attempts').glob('*.json')if not (self.root/'receipts'/p.name).exists()and not (self.root/'resolutions'/p.name).exists()]
    def accept(self,package,notice,asset_root,*,baseline=None,scope=None,fault=None):
        if scope is None or set(scope)!={'kind','from','to','max_rows'}or package['kind']!=scope['kind']or not scope['from']<=package['scope']['from']<=package['scope']['to']<=scope['to']:raise TermError('UNAPPROVED_INPUT_SCOPE')
        verified=validate_package(package,asset_root)
        if sum(verified['counts'].values())>scope['max_rows']:raise TermError('INPUT_ROW_BUDGET')
        if notice.state!='prediction_inputs_ready'or notice.package_sha256!=verified['package_sha256']or notice.event_id!=package['event_id']or notice.scope!=package['scope']or notice.source_snapshot_id!=package['source_snapshot_id']:raise TermError('NOTICE_PACKAGE_BINDING')
        comparison=history_diff(package,baseline)if package['kind']=='history_b'else None
        gid=verified['package_sha256'];key=digest({'kind':package['kind'],'event_id':package['event_id'],'scope':package['scope']})
        fd=os.open(self.lock,os.O_RDWR|os.O_NOFOLLOW)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if self.pending():raise TermError('UNRESOLVED_GENERATION_ATTEMPT')
            receipt=self.root/'receipts'/(key+'.json')
            if receipt.exists():
                previous=read_json(receipt)
                if previous['generation_id']!=gid:raise TermError('EVENT_REUSED_WITH_DIFFERENT_INPUT')
                self.pin(gid);return {**previous,'status':'duplicate_ignored'}
            if (self.root/'resolutions'/(key+'.json')).exists():raise TermError('RESOLVED_EVENT_REQUIRES_NEW_EVENT')
            for path in (self.root/'receipts').glob('*.json'):
                record=read_json(path)
                if record['producer']==notice.producer and record['sequence']>=notice.sequence:raise TermError('STALE_INPUT_SEQUENCE')
            attempt={'generation_id':gid,'event_id':package['event_id'],'scope':package['scope'],'kind':package['kind'],'producer':notice.producer,'sequence':notice.sequence,'package_sha256':gid,'fixture':notice.fixture,'approved_scope':scope}
            write_new(self.root/'attempts'/(key+'.json'),attempt)
            stage=self.root/'staging'/(key+'-'+secrets.token_hex(5));stage.mkdir(mode=0o700);write_new(stage/'package.json',package);write_new(stage/'validation.json',verified)
            if fault:fault('staged')
            if digest(read_json(stage/'package.json'))!=gid:raise TermError('STAGE_HASH_MISMATCH')
            final=self.root/'generations'/gid
            if final.exists():raise TermError('GENERATION_COLLISION_REQUIRES_REVIEW')
            os.rename(stage,final);parent=os.open(final.parent,os.O_RDONLY|os.O_DIRECTORY);os.fsync(parent);os.close(parent)
            if fault:fault('renamed')
            self._verify_final(gid)
            done={**attempt,'status':'generation_accepted','comparison':comparison,'prediction_execution_allowed':False}
            write_new(receipt,done);return done
        finally:os.close(fd)
    def _verify_final(self,gid):
        if not isinstance(gid,str)or len(gid)!=64 or any(x not in 'abcdef0123456789'for x in gid):raise TermError('INVALID_GENERATION_ID')
        root=private(self.root/'generations'/gid);package=read_json(root/'package.json')
        if digest(package)!=gid:raise TermError('GENERATION_HASH_MISMATCH')
        return package
    def pin(self,gid):
        from analysis.prerace.notices import NoticeJournal
        NoticeJournal(self.root/'notices').assert_clear()
        if self.pending():raise TermError('UNRESOLVED_GENERATION_ATTEMPT')
        if not any(read_json(p)['generation_id']==gid for p in (self.root/'receipts').glob('*.json')):raise TermError('UNACCEPTED_GENERATION')
        return self._verify_final(gid)
    def resolve(self,key,decision):
        # Explicit operator decision only. Never called by accept or an auto retry.
        if not isinstance(key,str)or len(key)!=64 or any(x not in 'abcdef0123456789'for x in key):raise TermError('INVALID_ATTEMPT_ID')
        if set(decision)!={'attempt_sha256','action','operator'}or not decision['operator']or decision['action']not in ('abandon_before_finalize','accept_verified_final'):raise TermError('EXPLICIT_RECOVERY_DECISION_REQUIRED')
        fd=os.open(self.lock,os.O_RDWR|os.O_NOFOLLOW)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);attempt=read_json(self.root/'attempts'/(key+'.json'))
            if digest(attempt)!=decision['attempt_sha256']:raise TermError('RECOVERY_ATTEMPT_CHANGED')
            final=self.root/'generations'/attempt['generation_id']
            if decision['action']=='abandon_before_finalize':
                if final.exists():raise TermError('FINAL_EXISTS_MUST_VERIFY')
            else:
                self._verify_final(attempt['generation_id']);write_new(self.root/'receipts'/(key+'.json'),{**attempt,'status':'manually_reconciled_final','prediction_execution_allowed':False})
            write_new(self.root/'resolutions'/(key+'.json'),decision)
        finally:os.close(fd)
