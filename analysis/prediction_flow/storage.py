"""Private append-only preparation artifacts, with explicit uncertain-final recovery."""
import fcntl,os,secrets,re
from pathlib import Path
from contextlib import contextmanager
from analysis.prerace.generation_store import private,write_new
from analysis.prerace.term_contract import digest,read_json,TermError

class ArtifactStore:
 def __init__(self,root):
  self.root=private(root);resolved=self.root.resolve();home=Path.home()
  if any(x==resolved or x in resolved.parents for x in [Path(__file__).resolve().parents[2],home/'boatrace-dashboard',home/'boatrace-dashboard-releases',home/'boatrace-dashboard-backups']):raise TermError('DEDICATED_FLOW_STORE_REQUIRED')
  for n in ['attempts','receipts','objects','staging','resolutions']:(self.root/n).mkdir(mode=0o700,exist_ok=True);private(self.root/n)
 @contextmanager
 def lock(self):
  fd=os.open(self.root/'store.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
  try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);yield
  finally:os.close(fd)
 def pending(self):return [p.stem for p in (self.root/'attempts').glob('*.json')if not(self.root/'receipts'/p.name).exists()and not(self.root/'resolutions'/p.name).exists()]
 def clear(self):
  if self.pending():raise TermError('UNRESOLVED_FLOW_ARTIFACT')
 def get(self,key):
  if not isinstance(key,str)or not re.fullmatch('[a-f0-9]{64}',key):raise TermError('ARTIFACT_IDENTIFIER')
  receipt=read_json(self.root/'receipts'/(key+'.json'));obj=read_json(self.root/'objects'/key/'payload.json')
  if receipt['sha256']!=key or digest(obj)!=key:raise TermError('ARTIFACT_HASH_MISMATCH')
  return obj
 def accept(self,payload,*,identity,sequence,validate,fault=None):
  validate(payload);key=digest(payload)
  with self.lock():
   self.clear()
   if(self.root/'receipts'/(key+'.json')).exists():self.get(key);return {'status':'duplicate','sha256':key}
   for p in(self.root/'receipts').glob('*.json'):
    old=read_json(p)
    if old['identity']==identity and sequence<=old['sequence']:raise TermError('OLDER_OR_CONFLICTING_ARTIFACT')
   attempt={'sha256':key,'identity':identity,'sequence':sequence};write_new(self.root/'attempts'/(key+'.json'),attempt)
   stage=self.root/'staging'/(key+'-'+secrets.token_hex(5));stage.mkdir(mode=0o700);write_new(stage/'payload.json',payload)
   if fault:fault('staged')
   if digest(read_json(stage/'payload.json'))!=key:raise TermError('STAGED_ARTIFACT_MISMATCH')
   os.rename(stage,self.root/'objects'/key);fd=os.open(self.root/'objects',os.O_RDONLY|os.O_DIRECTORY);os.fsync(fd);os.close(fd)
   if fault:fault('renamed')
   write_new(self.root/'receipts'/(key+'.json'),{**attempt,'status':'accepted'});return {'status':'accepted','sha256':key}
 def reconcile_final(self,key,expected_attempt_sha256,validate):
  with self.lock():
   attempt=read_json(self.root/'attempts'/(key+'.json'))
   if digest(attempt)!=expected_attempt_sha256:raise TermError('RECONCILIATION_ATTEMPT_CHANGED')
   payload=read_json(self.root/'objects'/key/'payload.json');validate(payload)
   if digest(payload)!=key:raise TermError('RECONCILIATION_HASH_MISMATCH')
   write_new(self.root/'receipts'/(key+'.json'),{**attempt,'status':'operator_reconciled'});write_new(self.root/'resolutions'/(key+'.json'),{'attempt_sha256':expected_attempt_sha256,'action':'verified_final'})
