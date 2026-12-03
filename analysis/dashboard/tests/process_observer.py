"""Artificial process observer around the production owned-process API."""
import ctypes
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from dashboard_process import run_owned
from process_supervisor import descendants
from dashboard_files import entry_lock

def main():
 mode=sys.argv[1];ctypes.CDLL(None).prctl(36,1,0,0,0)
 def deny(event,args):
  if event.startswith("socket."):raise RuntimeError("network forbidden")
 sys.addaudithook(deny)
 result={"mode":mode,"surviving_fixture_child":False,"cleanup":False}
 with tempfile.TemporaryDirectory(prefix="dashboard-process-") as tmp:
  pidfile=Path(tmp)/"pids.json"
  try:
   try:
    if mode in ("parent-term","parent-int","php-parent-term"):
     if mode=="php-parent-term":
      blocked="exec,shell_exec,system,passthru,popen,fsockopen,pfsockopen,stream_socket_client,stream_socket_server,socket_create,curl_init,dl"
      parent=subprocess.Popen(["php","-n","-d","extension=posix","-d","disable_functions="+blocked,str(Path(__file__).with_name("php_process_fixture.php"))],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
      parent.stdin.write(json.dumps({"mode":"parent-detached","pidfile":str(pidfile)}));parent.stdin.close();parent.stdin=None
     else:
      parent=subprocess.Popen([sys.executable,"-B",str(Path(__file__).with_name("process_owner_fixture.py")),str(pidfile)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
     deadline=time.monotonic()+3
     while not pidfile.exists():
      if time.monotonic()>deadline:raise RuntimeError("Parent fixture startup timeout")
      time.sleep(.01)
     fd=os.pidfd_open(parent.pid)
     try:signal.pidfd_send_signal(fd,signal.SIGTERM if mode in ("parent-term","php-parent-term") else signal.SIGINT)
     finally:os.close(fd)
     parent.communicate(timeout=5)
     # Parent death must not release its lock while owned descendants still run.
     deadline=time.monotonic()+4
     while time.monotonic()<deadline:
      try:
       with entry_lock(Path(tmp),"single"):
        meta=json.loads(pidfile.read_text())
        if Path("/proc",str(meta["root"])).exists() or Path("/proc",str(meta["child"])).exists():
         raise RuntimeError("Lock released before child cleanup")
        break
      except BlockingIOError:time.sleep(.01)
     deadline=time.monotonic()+4
     while descendants() and time.monotonic()<deadline:
      try:
       while os.waitpid(-1,os.WNOHANG)[0]:pass
      except ChildProcessError:pass
      time.sleep(.02)
     result["outcome"]="stopped"
    else:
     code,out,err=run_owned([sys.executable,"-B",str(Path(__file__).with_name("process_fixture.py")),mode,str(pidfile)],1)
     result["outcome"]="normal" if code==0 else "stopped"
   except RuntimeError:result["outcome"]="stopped"
   result["surviving_fixture_child"]=bool(descendants())
  finally:
   # Only adopted descendants of THIS private observer are eligible for cleanup.
   for pid in descendants():
    try:
     fd=os.pidfd_open(pid)
     try:signal.pidfd_send_signal(fd,signal.SIGKILL)
     finally:os.close(fd)
    except ProcessLookupError:pass
   deadline=time.monotonic()+3
   while time.monotonic()<deadline:
    try:
     pid,_=os.waitpid(-1,os.WNOHANG)
     if pid==0:time.sleep(.01);continue
    except ChildProcessError:break
   result["cleanup"]=not bool(descendants())
 print(json.dumps(result))
if __name__=="__main__":main()
