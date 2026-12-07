"""Disposable local transport peer wrapping the pinned Ubuntu producer/receiver.
Never a production listener. Only AF_UNIX in a private /tmp bridge-fixture-* root.
"""
import base64,hashlib,os,socket,struct,threading,subprocess,sys,importlib,stat,fcntl,time
from pathlib import Path
from datetime import timedelta
from analysis.bridge_adapters.transport import strict,read_frame,send_frame,FORMAT,NAMESPACE
from analysis.prerace.term_contract import canonical,digest,TermError,read_json

def load_producer(root,expected):
 root=Path(root).resolve()
 for name,sha in expected.items():
  p=root/name
  if p.is_symlink()or hashlib.sha256(p.read_bytes()).hexdigest()!=sha:raise TermError('PINNED_UBUNTU_SOURCE_CHANGED')
 path=str(root/'boatrace/scripts')
 if path not in sys.path:sys.path.insert(0,path)
 import step7_bridge
 if Path(step7_bridge.__file__).resolve().parent!=root/'boatrace/scripts/step7_bridge':raise TermError('UBUNTU_IMPORT_COLLISION')
 return importlib.import_module('step7_bridge.results').PredictionResultReceiver

class UnixBridgeFixture:
 def __init__(self,root,*,signer,clock,streams,receiver):
  self.root=Path(root).resolve()
  if self.root.parent!=Path('/tmp')or not self.root.name.startswith('bridge-fixture-')or self.root.stat().st_uid!=os.getuid()or self.root.stat().st_mode&0o077:raise TermError('FIXTURE_PRIVATE_TMP_ROOT')
  self.signer=signer;self.clock=clock;self.streams=streams;self.receiver=receiver;self.path=self.root/'peer.sock'
  self.stop=threading.Event();self.drop=None;self.mutate=None;self.errors=[];self.requests=[]
 def __enter__(self):
  if self.path.exists():raise TermError('FIXTURE_SOCKET_EXISTS')
  self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.sock.bind(str(self.path));self.path.chmod(0o600);self.sock.listen(8);self.sock.settimeout(.1)
  self.thread=threading.Thread(target=self.serve,daemon=True);self.thread.start();return self
 def __exit__(self,*_):
  self.stop.set();self.thread.join(timeout=3);self.sock.close()
  if self.thread.is_alive():raise TermError('FIXTURE_SERVER_NOT_REAPED')
  self.path.unlink(missing_ok=True)
 def proof(self,key,status='accepted'):
  store=self.receiver.store
  receipt=store.root/'receipts'/(key+'.json');obj=store.root/'objects'/key/'payload.json'
  if not receipt.exists()or not obj.exists()or store.pending():return {'status':'not_proven','sha256':key}
  p=read_json(obj)
  if digest(p)!=key:raise TermError('RECEIVER_STORED_OBJECT_CHANGED')
  return {'status':status,'sha256':key,'object_verified':True,'sequence':p['sequence'],'b_generation':p['b_generation'],'exhibition_generation':p['exhibition_generation'],'models_sha256':digest(p['models']),'formal_eligible':p['formal_eligible']}
 def handle(self,q):
  if set(q)!={'format','request_id','challenge','operation','stream','payload'}or q['format']!=FORMAT:raise TermError('FIXTURE_REQUEST_SCHEMA')
  import re
  if not re.fullmatch('[a-f0-9]{32}',q['request_id'])or not re.fullmatch('[a-f0-9]{64}',q['challenge']):raise TermError('FIXTURE_REQUEST_ID')
  op=q['operation'];role=q['stream']
  if op=='latest':
   selector=q['payload']
   if selector and(role!='exhibition'or set(selector)!={'race_code'}):raise TermError('FIXTURE_STREAM_SELECTOR')
   name=role+(':'+selector['race_code']if selector else'')
   state=self.streams[name];root=state['root']
   fd=os.open(root/'producer.lock',os.O_RDONLY|os.O_NOFOLLOW)
   until=time.monotonic()+1
   try:
    while True:
     try:fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB);break
     except BlockingIOError:
      if time.monotonic()>=until:raise TermError('PRODUCER_BUSY')
      time.sleep(.01)
    if list((root/'attempts').glob('*.pending.json')):raise TermError('PRODUCER_PENDING')
    first=(root/'latest-index.json').read_bytes()
    package=state.get('packages',{}).get(strict(first)['package_sha256'],state.get('package'))
    if package is None or digest(package)!=strict(first)['package_sha256']:raise TermError('PRODUCER_PACKAGE_NOT_VISIBLE')
    files={'index':first,'event':(root/'latest-event.json').read_bytes(),'index_signature':(root/'latest-index.json.sig').read_bytes(),'event_signature':(root/'latest-event.json.sig').read_bytes(),'package':canonical(package)}
    if first!=(root/'latest-index.json').read_bytes():raise TermError('PRODUCER_LATEST_CHANGED')
    return {'stream':role,'files':{k:base64.b64encode(v).decode()for k,v in files.items()}}
   finally:os.close(fd)
  if role!='result':raise TermError('FIXTURE_RESULT_STREAM')
  if op=='return':
   p=q['payload']['packet']
   # Serial receive encloses the Ubuntu receiver's observation-order check and
   # locked store operation. No bypass writer may share this fixture namespace.
   receipt=self.receiver.receive(p);return self.proof(receipt['sha256'],receipt['status'])
  if op=='receipt':return self.proof(q['payload']['sha256'])
  raise TermError('FIXTURE_OPERATION')
 def serve(self):
  while not self.stop.is_set():
   try:conn,_=self.sock.accept()
   except socket.timeout:continue
   except OSError:break
   with conn:
    conn.settimeout(2)
    try:
     _,uid,_=struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
     if uid!=os.getuid():raise TermError('FIXTURE_CLIENT_UID')
     q=strict(read_frame(conn));self.requests.append(q)
     if self.drop=='before':self.drop=None;continue
     try:payload=self.handle(q)
     except Exception as e:
      reason=str(e)
      payload={'error':reason if __import__('re').fullmatch('[A-Z0-9_]{1,100}',reason)else'PRODUCER_ERROR'}
     if self.drop=='after_receive'and q['operation']=='return':self.drop=None;continue
     now=self.clock();body={'format':FORMAT,'request_id':q['request_id'],'challenge':q['challenge'],'request_sha256':digest(q),'operation':q['operation'],'stream':q['stream'],'producer':self.signer.trust['producer'],'epoch':self.signer.trust['epoch'],'issued_at':now.isoformat(),'expires_at':(now+timedelta(seconds=20)).isoformat(),'payload_sha256':digest(payload)}
     if self.mutate:self.mutate(body,payload)
     raw=canonical(body);signature=self.signer.sign(body,'transport-'+q['request_id'],namespace=NAMESPACE,raw=raw).read_bytes()
     wire={'response':base64.b64encode(raw).decode(),'signature':base64.b64encode(signature).decode(),'payload':payload}
     send_frame(conn,canonical(wire))
    except (BrokenPipeError,ConnectionResetError,socket.timeout):pass
    except Exception as e:self.errors.append(type(e).__name__)
