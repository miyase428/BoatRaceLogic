"""Pinned notice delivery and preparation-only Ubuntu return; no operational entry."""
import base64
import hashlib
import os
import threading
from pathlib import Path
from analysis.prerace.term_contract import TermError,digest,read_json,canonical
from analysis.prerace.generation_store import write_new
from analysis.prediction_flow.storage import ArtifactStore
from analysis.prediction_flow.results import validate_result
from .transport import STREAMS,strict,unb64,private_store

class LatestDelivery:
 def __init__(self,channel,*,trust_by_stream,root,clock,selectors=None,journal_root=None,side_evidence=None):
  if set(trust_by_stream)-set(STREAMS)or not trust_by_stream:raise TermError('DELIVERY_STREAM_TRUST')
  self.side=side_evidence;self.side_packets={};self.signed_hashes={};self.channel=channel;self.trust=trust_by_stream;self.root=private_store(root).root;self.clock=clock;self.packages={};self.selectors={}if selectors is None else selectors;self.notice_root=None if journal_root is None else private_store(journal_root).root
 def refresh(self,journal):
  with self.channel._thread_lock:return self._refresh(journal)
 def _refresh(self,journal):
  # No success cache can survive an incomplete/failed latest refresh.
  self.packages={};self.side_packets={};self.signed_hashes={};notices={};packages={};sides={};signed_hashes={}
  try:
   for role,trust in self.trust.items():
    selector=self.selectors.get(role,{})
    if selector and(role!='exhibition'or set(selector)!={'race_code'}or not __import__('re').fullmatch('[0-9]{8}[A-Z]{3}[0-9]{2}',selector['race_code'])):raise TermError('DELIVERY_SELECTOR')
    wire=self.channel.request('latest',role,selector)
    if set(wire)=={'error'}and __import__('re').fullmatch('[A-Z0-9_]{1,100}',wire['error']):raise TermError('UPSTREAM_'+wire['error'])
    if set(wire)!=({'stream','files','side_evidence'}if self.side is not None and role in ('prediction','exhibition')else{'stream','files'})or wire['stream']!=role:raise TermError('DELIVERY_STREAM_BINDING')
    files=wire['files']
    if set(files)!={'index','event','index_signature','event_signature','package'}:raise TermError('DELIVERY_PACKET_FIELDS')
    raw={k:unb64(v,16*1024*1024)for k,v in files.items()}
    signed_hashes[role]={'index':hashlib.sha256(raw['index']).hexdigest(),'event':hashlib.sha256(raw['event']).hexdigest()}
    index,event=strict(raw['index']),strict(raw['event'])
    # Per-stream durable high watermarks prevent one scope masking another.
    from analysis.prerace.notices import NoticeJournal
    stream_root=(self.notice_root or journal.root)/(role+('-'+selector['race_code']if selector else''));stream_root.mkdir(mode=0o700,exist_ok=True)
    own=NoticeJournal(stream_root)
    sigs={}
    for name in ('index_signature','event_signature'):
     p=self.root/'staging'/(hashlib.sha256(raw[name]).hexdigest()+'.sig')
     if not p.exists():
      fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
      with os.fdopen(fd,'wb')as f:f.write(raw[name])
     if p.is_symlink()or p.read_bytes()!=raw[name]:raise TermError('DELIVERY_SIGNATURE_CHANGED')
     sigs[name]=p
    notice=own.observe(index,event,index_signature=sigs['index_signature'],event_signature=sigs['event_signature'],trust=trust,now=self.clock(),index_bytes=raw['index'],event_bytes=raw['event'])
    package=strict(raw['package'])
    if selector and package.get('race_code')!=selector['race_code']:raise TermError('DELIVERY_RACE_SELECTOR_BINDING')
    if digest(package)!=notice.package_sha256:raise TermError('DELIVERY_PACKAGE_HASH')
    if package.get('event_id')!=notice.event_id:raise TermError('DELIVERY_PACKAGE_EVENT')
    # STEP7-A completion objects have no source_snapshot_id; never invent one.
    if package.get('format')!='dashboard-acquisition-completion/v1'and package.get('source_snapshot_id')!=notice.source_snapshot_id:raise TermError('DELIVERY_PACKAGE_SNAPSHOT')
    notices[role]=notice;packages[role]=package
    if 'side_evidence'in wire:sides[role]=wire['side_evidence']
   self.packages=packages;self.side_packets=sides;self.signed_hashes=signed_hashes;return notices
  except Exception:
   self.packages={};self.side_packets={};self.signed_hashes={};raise

 def verify_pair(self,notices,b,ex=None):
  if self.side is None:return verify_readiness_pair(notices,b)
  side=self.side_packets.get('prediction',{})
  if set(side)!={'link','historical_results','history_package'}:raise TermError('LINK_DELIVERY_FIELDS')
  historical_results_raw=unb64(side['historical_results'],16*1024*1024);historical_results=strict(historical_results_raw)
  history_raw=unb64(side['history_package'],16*1024*1024);history=strict(history_raw)
  from analysis.prerace.snapshot_contract import validate_package
  validate_package(history)
  self.side.link(side['link'],notices=notices,completion=self.packages['historical'],historical_results=historical_results,historical_results_sha256=hashlib.sha256(historical_results_raw).hexdigest(),history=history,history_sha256=hashlib.sha256(history_raw).hexdigest(),b=b)
  if ex is not None:
   evidence=self.side_packets.get('exhibition',{})
   if set(evidence)!={'ready','delivery'}:raise TermError('EX_READY_DELIVERY_FIELDS')
   self.side.exhibition(evidence['ready'],evidence['delivery'],notice=notices['exhibition'],notice_hashes=self.signed_hashes['exhibition'],b=b,ex=ex)
  return True

def verify_readiness_pair(notices,b,*,strict_legacy_pair=True):
 if set(notices)-{'historical','prediction','exhibition'}or not {'historical','prediction'}<=set(notices):raise TermError('DELIVERY_INDEPENDENT_SCOPES')
 a,p=notices['historical'],notices['prediction']
 from analysis.prerace.term_contract import day
 from datetime import timedelta
 target=day(b['scope']['from'])
 if a.state!='historical_results_ready'or p.state!='prediction_inputs_ready'or a.scope['to']!=str(target-timedelta(days=1))or p.scope!=b['scope']or p.package_sha256!=digest(b):raise TermError('DELIVERY_READINESS_SCOPE')
 if strict_legacy_pair and(a.event_id!=p.event_id or a.source_snapshot_id!=p.source_snapshot_id):raise TermError('PRODUCER_STEP7A_B_LINK_REQUIRES_AGREEMENT')
 if not strict_legacy_pair:raise TermError('READINESS_CONTRACT_RELAXATION_NOT_APPROVED')
 return True

class ReturnDelivery:
 def __init__(self,channel,root):
  self.channel=channel;self.store=private_store(root);self._thread_lock=threading.RLock()
 def clear(self):
  with self._thread_lock:
   self.store.clear()
   if self.channel.pending():raise TermError('BRIDGE_PENDING_NO_RETRY')
 def _proof(self,proof,p):
  if set(proof)=={'status','sha256','object_verified'}:
   if proof['status']not in ('accepted','duplicate')or proof['sha256']!=digest(p)or proof['object_verified']is not True:raise TermError('RETURN_ACK_BINDING')
   validate_result(p);return proof
  required={'status','sha256','object_verified','sequence','b_generation','exhibition_generation','models_sha256','formal_eligible'}
  if set(proof)!=required or proof['status']not in ('accepted','duplicate')or proof['sha256']!=digest(p)or proof['object_verified']is not True or proof['sequence']!=p['sequence']or proof['b_generation']!=p['b_generation']or proof['exhibition_generation']!=p['exhibition_generation']or proof['models_sha256']!=digest(p['models'])or proof['formal_eligible']is not False:raise TermError('RETURN_ACK_BINDING')
  return proof
 def receive(self,p):
  validate_result(p)
  if len(canonical(p))>16*1024*1024:raise TermError('RETURN_PACKAGE_BUDGET')
  key=digest(p)
  with self._thread_lock,self.store.lock():
   self.clear();receipt=self.store.root/'receipts'/(key+'.json')
   if receipt.exists():
    old=read_json(receipt)
    if old['sha256']!=key:raise TermError('RETURN_RECEIPT_CHANGED')
    return {'status':'duplicate','sha256':key}
   write_new(self.store.root/'attempts'/(key+'.json'),{'sha256':key,'packet':p})
   proof=self._proof(self.channel.request('return','result',{'packet':p}),p)
   write_new(receipt,proof)
   return {'status':proof['status'],'sha256':key}
 def get(self,key):
  if not isinstance(key,str)or not __import__('re').fullmatch('[a-f0-9]{64}',key):raise TermError('RETURN_HASH')
  with self._thread_lock:
   self.clear();p=read_json(self.store.root/'attempts'/(key+'.json'))['packet'];validate_result(p)
   if digest(p)!=key:raise TermError('RETURN_STORED_PACKET_CHANGED')
   self._proof(read_json(self.store.root/'receipts'/(key+'.json')),p);return p
 def reconcile(self,key):
  if not isinstance(key,str)or not __import__('re').fullmatch('[a-f0-9]{64}',key):raise TermError('RETURN_HASH')
  with self._thread_lock,self.store.lock():
   attempt=read_json(self.store.root/'attempts'/(key+'.json'));p=attempt['packet'];validate_result(p)
   if digest(p)!=key:raise TermError('RETURN_PENDING_PACKET_CHANGED')
   requests=[]
   for request_id in self.channel.pending():
    pending=read_json(self.channel.store.root/'attempts'/(request_id+'.json'))['request']
    if pending['operation']=='return'and digest(pending['payload'].get('packet'))==key:requests.append(request_id)
   if len(requests)!=1:raise TermError('RETURN_RECEIPT_MANUAL_RECONCILIATION')
   proof=self._proof(self.channel.resolve_verified_return(requests[0],key),p)
   write_new(self.store.root/'receipts'/(key+'.json'),proof)
   write_new(self.store.root/'resolutions'/(key+'.json'),{'action':'authenticated_receiver_receipt_verified','sha256':key})
   return proof
