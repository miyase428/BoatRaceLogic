"""Final Ubuntu endpoint, local AF_UNIX only; artificial signing keys."""
import socket,struct,os
from .unix_fixture import UnixBridgeFixture
from analysis.bridge_adapters.transport import read_frame,send_frame,strict
from analysis.prerace.term_contract import TermError

class UbuntuEndpointFixture(UnixBridgeFixture):
 def __enter__(self):
  from step7_bridge.transport_endpoint import IsolatedBridgeEndpoint
  def latest(stream,arg):
   q={'format':'boatrace-bridge-transport-proposal/v1','request_id':'0'*32,'challenge':'0'*64,'operation':'latest','stream':stream,'payload':arg}
   value=super(UbuntuEndpointFixture,self).handle(q)
   name=stream+(':'+arg['race_code']if arg else'')
   side=self.streams[name].get('side_evidence')
   if side is not None:value['side_evidence']=side
   return value
  self.endpoint=IsolatedBridgeEndpoint(root=self.root/'actual-endpoint',producer=self.signer.trust['producer'],epoch=self.signer.trust['epoch'],identity=self.signer.trust['identity'],signing_key=self.signer.key,latest=latest,receiver=self.receiver,clock=self.clock)
  return super().__enter__()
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
     raw=read_frame(conn);q=strict(raw);self.requests.append(q)
     if self.drop=='before':self.drop=None;continue
     result=self.endpoint.handle(raw)
     if self.drop=='after_receive'and q['operation']=='return':self.drop=None;continue
     send_frame(conn,result)
    except (BrokenPipeError,ConnectionResetError,socket.timeout):pass
    except Exception as e:self.errors.append(str(e))
