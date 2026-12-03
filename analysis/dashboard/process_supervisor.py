"""Dedicated Linux subreaper. Owns only children created by this supervisor."""
import argparse
import ctypes
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time

def descendants():
    rows={}
    for name in os.listdir("/proc"):
        if not name.isdigit():continue
        try:
            raw=(Path("/proc")/name/"stat").read_text()
            rest=raw[raw.rfind(")")+2:].split()
            rows[int(name)]=(int(rest[1]),rest[19])
        except (OSError,ValueError,IndexError):pass
    owned={os.getpid()};changed=True
    while changed:
        extra={pid for pid,(ppid,start) in rows.items() if ppid in owned}
        changed=not extra.issubset(owned);owned|=extra
    return {pid:rows[pid] for pid in owned if pid!=os.getpid()}

def supervise(command,timeout,watch_stdin=False):
    if ctypes.CDLL(None).prctl(36,1,0,0,0)!=0:raise RuntimeError("Subreaper unavailable")
    stopping=False
    def interrupted(signum,frame):
        nonlocal stopping
        stopping=True
    for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):signal.signal(sig,interrupted)
    child=None;handles={};sel=selectors.DefaultSelector()
    def capture():
        for pid,(_,start) in descendants().items():
            identity=(pid,start)
            if identity in handles:continue
            try:
                fd=os.pidfd_open(pid)
                current=descendants().get(pid)
                if current is None or current[1]!=start:os.close(fd);continue
                handles[identity]=fd
            except ProcessLookupError:pass
    def send(sig):
        capture()
        for fd in handles.values():
            try:signal.pidfd_send_signal(fd,sig)
            except ProcessLookupError:pass
    def reap():
        while True:
            try:
                pid,_=os.waitpid(-1,os.WNOHANG)
                if pid==0:break
            except ChildProcessError:break
    result=1
    output={"out":bytearray(),"err":bytearray()}
    try:
        child=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        for stream,target in ((child.stdout,"out"),(child.stderr,"err")):
            os.set_blocking(stream.fileno(),False);sel.register(stream,selectors.EVENT_READ,target)
        if watch_stdin:
            os.set_blocking(0,False);sel.register(0,selectors.EVENT_READ,None)
        deadline=time.monotonic()+timeout;total=0
        while True:
            capture()
            if stopping or time.monotonic()>=deadline:result=124;break
            for key,mask in sel.select(.03):
                if key.data is None:
                    if os.read(0,4096)==b"":stopping=True
                    continue
                data=os.read(key.fd,65536)
                if not data:sel.unregister(key.fileobj);continue
                total+=len(data)
                if total>16*1024*1024:stopping=True;break
                output[key.data].extend(data)
            rc=child.poll()
            if rc is not None:result=rc;break
    finally:
        capture();send(signal.SIGTERM)
        deadline=time.monotonic()+.3
        while descendants() and time.monotonic()<deadline:
            capture();reap();time.sleep(.01)
        send(signal.SIGKILL)
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            capture();send(signal.SIGKILL)
            if child is not None:child.poll()
            reap()
            if not descendants():break
            time.sleep(.01)
        if descendants():raise RuntimeError("Owned process cleanup incomplete")
        if child is not None:
            child.wait(timeout=1)
            for stream,target in ((child.stdout,"out"),(child.stderr,"err")):
                while True:
                    try:data=os.read(stream.fileno(),65536)
                    except BlockingIOError:break
                    if not data:break
                    output[target].extend(data)
                    if sum(map(len,output.values()))>16*1024*1024:raise RuntimeError("Child output limit")
                stream.close()
        for fd in handles.values():os.close(fd)
        sel.close()
    sys.stdout.buffer.write(output["out"]);sys.stdout.buffer.flush()
    sys.stderr.buffer.write(output["err"]);sys.stderr.buffer.flush()
    return result

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--timeout",type=float,required=True)
    parser.add_argument("--watch-stdin",action="store_true")
    parser.add_argument("command",nargs=argparse.REMAINDER)
    a=parser.parse_args();command=a.command
    if command and command[0]=="--":command=command[1:]
    if not command or not 0<a.timeout<=3600:parser.error("Invalid process request")
    return supervise(command,a.timeout,a.watch_stdin)
if __name__=="__main__":raise SystemExit(main())
