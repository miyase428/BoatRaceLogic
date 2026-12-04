"""All synchronization subprocesses use a dedicated owned-tree supervisor."""
from pathlib import Path
import subprocess
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from dashboard_files import held_lock_fds

def run_owned(command,timeout,*,python=None,checkpoint=None):
    supervisor=Path(__file__).with_name("process_supervisor.py")
    proc=subprocess.Popen([python or sys.executable,str(supervisor),
                           "--timeout",str(timeout),"--watch-stdin","--",*command],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,pass_fds=tuple(held_lock_fds))
    control=proc.stdin
    proc.stdin=None  # keep the ownership channel open while communicate drains output
    try:
        deadline=time.monotonic()+timeout+5
        while True:
            if checkpoint:checkpoint()
            remaining=deadline-time.monotonic()
            if remaining<=0:raise RuntimeError("Owned process timed out")
            try:
                stdout,stderr=proc.communicate(timeout=min(.1,remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        if proc.returncode==124:raise RuntimeError("Owned process timed out")
        return proc.returncode,stdout,stderr
    except BaseException:
        proc.terminate()
        try:proc.communicate(timeout=4)
        except subprocess.TimeoutExpired:
            proc.kill();proc.communicate(timeout=1)
        raise
    finally:
        control.close()
