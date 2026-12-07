"""Bounded authenticated transport preparation. No production SSH is executed."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import threading
import struct
from datetime import datetime
from analysis.prerace.term_contract import TermError,canonical,digest,instant,JST
from analysis.prerace.notices import _signature
from analysis.prerace.generation_store import write_new
from analysis.prediction_flow.storage import ArtifactStore

MAX_WIRE=32*1024*1024
FORMAT='boatrace-bridge-transport-proposal/v1'
NAMESPACE='boatrace-bridge-transport'
STREAMS=('historical','prediction','exhibition')

def strict(raw):
 if not isinstance(raw,bytes)or len(raw)>MAX_WIRE:raise TermError('BRIDGE_MESSAGE_SIZE')
 def pairs(values):
  out={}
  for k,v in values:
   if k in out:raise TermError('BRIDGE_DUPLICATE_KEY')
   out[k]=v
  return out
 def bad(_):raise TermError('BRIDGE_DECIMAL_STRING_REQUIRED')
 try:return json.loads(raw,object_pairs_hook=pairs,parse_float=bad,parse_constant=bad)
 except (UnicodeDecodeError,ValueError)as e:raise TermError('BRIDGE_JSON')from e

def unb64(value,limit=MAX_WIRE):
 if not isinstance(value,str)or len(value)>limit*4//3+8:raise TermError('BRIDGE_BASE64_SIZE')
 try:raw=base64.b64decode(value,validate=True)
 except (ValueError,TypeError)as e:raise TermError('BRIDGE_BASE64')from e
 if len(raw)>limit:raise TermError('BRIDGE_BASE64_SIZE')
 return raw

def read_frame(sock):
 def read(n):
  result=b''
  while len(result)<n:
   more=sock.recv(n-len(result))
   if not more:raise TermError('BRIDGE_INTERRUPTED_FRAME')
   result+=more
  return result
 n=struct.unpack('!I',read(4))[0]
 if not 0<n<=MAX_WIRE:raise TermError('BRIDGE_FRAME_SIZE')
 return read(n)

def send_frame(sock,raw):
 if not 0<len(raw)<=MAX_WIRE:raise TermError('BRIDGE_FRAME_SIZE')
 sock.sendall(struct.pack('!I',len(raw))+raw)

class DisabledSSHTransport:
 """Operational endpoint remains uncallable until a separately reviewed implementation."""
 def __init__(self,config):
  if config.get('enabled')is not False:raise TermError('PRODUCTION_TRANSPORT_NOT_APPROVED')
 def exchange(self,_request):raise TermError('PRODUCTION_TRANSPORT_DISABLED')

class UnixFixtureTransport:
 def __init__(self,path,*,timeout=5):
  self.path=Path(path)
  if not .1<=timeout<=10:raise TermError('BRIDGE_TIMEOUT_BOUNDS')
  self.timeout=timeout
 def exchange(self,request):
  parent=self.path.parent
  if parent.parent!=Path('/tmp')or not re.fullmatch('bridge-fixture-[A-Za-z0-9_-]+',parent.name):raise TermError('BRIDGE_FIXTURE_SOCKET_ONLY')
  st=parent.lstat()
  if parent.is_symlink()or parent.resolve()!=parent or not parent.is_dir()or st.st_uid!=os.getuid()or stat.S_IMODE(st.st_mode)!=0o700:raise TermError('BRIDGE_PRIVATE_SOCKET_DIRECTORY')
  st=self.path.lstat()
  if not stat.S_ISSOCK(st.st_mode)or st.st_uid!=os.getuid()or stat.S_IMODE(st.st_mode)!=0o600:raise TermError('BRIDGE_SOCKET_IDENTITY')
  with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)as s:
   s.settimeout(self.timeout);s.connect(str(self.path))
   _pid,uid,_gid=struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
   if uid!=os.getuid():raise TermError('BRIDGE_PEER_IDENTITY')
   send_frame(s,canonical(request));return read_frame(s)

def private_store(root):
 p=Path(root);p.mkdir(mode=0o700,exist_ok=True)
 return ArtifactStore(p)

class ChallengeChannel:
 def __init__(self,*,root,transport,trust,clock=None):
  self.store=private_store(root);self.transport=transport;self.trust=trust;self._thread_lock=threading.RLock()
  self.clock=clock or(lambda:datetime.now(JST))
  if set(trust)!={'producer','epoch','identity','allowed_signers','allowed_signers_sha256','max_age_seconds'}:raise TermError('BRIDGE_EXPLICIT_TRUST')
  if type(trust['max_age_seconds'])is not int or not 1<=trust['max_age_seconds']<=30:raise TermError('BRIDGE_MAX_AGE')
 def pending(self):
  with self._thread_lock:return self.store.pending()
 def request(self,operation,stream,payload=None,*,reconcile_pending=False,latest_reconciliation=None):
  if operation not in ('latest','return','receipt'):raise TermError('BRIDGE_OPERATION')
  if(operation=='latest'and stream not in STREAMS)or(operation!='latest'and stream!='result'):raise TermError('BRIDGE_STREAM')
  if latest_reconciliation is not None:
   from analysis.prerace.term_contract import read_json
   if not isinstance(latest_reconciliation,str)or not re.fullmatch('[a-f0-9]{32}',latest_reconciliation):raise TermError('LATEST_RECONCILIATION_ID')
   original=read_json(self.store.root/'attempts'/(latest_reconciliation+'.json'))['request']
   if operation!='latest'or original['operation']!='latest'or original['stream']!=stream or self.pending()!=[latest_reconciliation]:raise TermError('LATEST_RECONCILIATION_SCOPE')
  if reconcile_pending and operation!='receipt':raise TermError('ONLY_RECEIPT_RECONCILIATION')
  payload={}if payload is None else payload
  request={'format':FORMAT,'request_id':secrets.token_hex(16),'challenge':secrets.token_hex(32),'operation':operation,'stream':stream,'payload':payload}
  key=request['request_id']
  with self._thread_lock,self.store.lock():
   if self.pending()and not(reconcile_pending or latest_reconciliation is not None):raise TermError('BRIDGE_PENDING_NO_RETRY')
   attempt={'request':request,'payload_sha256':digest(payload)}
   write_new(self.store.root/'attempts'/(key+'.json'),attempt)
   # A timeout, malformed response or bad signature leaves a persistent attempt.
   raw=self.transport.exchange(request);wire=strict(raw)
   if set(wire)!={'response','signature','payload'}:raise TermError('BRIDGE_RESPONSE_FIELDS')
   body=unb64(wire['response'],1024*1024);response=strict(body)
   fields={'format','request_id','challenge','request_sha256','operation','stream','producer','epoch','issued_at','expires_at','payload_sha256'}
   if set(response)!=fields or response['format']!=FORMAT:raise TermError('BRIDGE_RESPONSE_SCHEMA')
   for field in ('request_id','challenge','operation','stream'):
    if response[field]!=request[field]:raise TermError('BRIDGE_CHALLENGE_BINDING')
   t=self.trust
   if response['producer']!=t['producer']or response['epoch']!=t['epoch']or response['request_sha256']!=digest(request):raise TermError('BRIDGE_PRODUCER_OR_EPOCH')
   signer=Path(t['allowed_signers']);st=signer.lstat()
   if signer.is_symlink()or not signer.is_file()or st.st_uid!=os.getuid()or stat.S_IMODE(st.st_mode)!=0o600:raise TermError('BRIDGE_PRIVATE_TRUST_FILE')
   if hashlib.sha256(signer.read_bytes()).hexdigest()!=t['allowed_signers_sha256']:raise TermError('BRIDGE_TRUST_CHANGED')
   signature=unb64(wire['signature'],16384);sig=self.store.root/'staging'/(key+'.sig')
   fd=os.open(sig,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
   with os.fdopen(fd,'wb')as f:f.write(signature)
   _signature(response,sig,t['allowed_signers'],t['identity'],NAMESPACE,body)
   now=self.clock();issued=instant(response['issued_at']);expires=instant(response['expires_at'])
   if not issued<=now<expires or not 0<(expires-issued).total_seconds()<=t['max_age_seconds']or(now-issued).total_seconds()>t['max_age_seconds']:raise TermError('BRIDGE_RESPONSE_STALE')
   if digest(wire['payload'])!=response['payload_sha256']:raise TermError('BRIDGE_PAYLOAD_HASH')
   write_new(self.store.root/'receipts'/(key+'.json'),{'request_sha256':digest(request),'response_sha256':hashlib.sha256(body).hexdigest(),'payload_sha256':response['payload_sha256']})
   if latest_reconciliation is not None:write_new(self.store.root/'resolutions'/(latest_reconciliation+'.json'),{'action':'fresh_authenticated_latest_read','new_request':key})
   return wire['payload']
 def resolve_verified_return(self,request_id,packet_hash):
  if not re.fullmatch('[a-f0-9]{32}',request_id):raise TermError('BRIDGE_REQUEST_ID')
  from analysis.prerace.term_contract import read_json
  attempt=read_json(self.store.root/'attempts'/(request_id+'.json'))
  if attempt['request']['operation']!='return'or digest(attempt['request']['payload'].get('packet'))!=packet_hash:raise TermError('BRIDGE_RETURN_RECONCILIATION_BINDING')
  proof=self.request('receipt','result',{'sha256':packet_hash},reconcile_pending=True)
  if proof.get('status')!='accepted'or proof.get('sha256')!=packet_hash or proof.get('object_verified')is not True:raise TermError('BRIDGE_RECEIPT_NOT_PROVEN_NO_RETRY')
  write_new(self.store.root/'resolutions'/(request_id+'.json'),{'action':'authenticated_receiver_receipt_verified','sha256':packet_hash})
  return proof
