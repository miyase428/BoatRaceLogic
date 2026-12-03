"""Artificial process only. Never imports synchronization or network libraries."""
import json
import os
from pathlib import Path
import signal
import sys
import time
mode, filename = sys.argv[1:]
if mode == "duplex":
    for i in range(64):
        os.write(1,b"x"*16384)
        os.write(2,b"y"*16384)
    raise SystemExit(0)
if mode == "normal":
    print(json.dumps({"date": "2026-11-28", "status": "dry_run_pass"}), flush=True)
    raise SystemExit(0)
if mode == "error":
    raise SystemExit(3)
if mode == "ignore":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
child = None
if mode == "detached":
    child = os.fork()
    if child == 0:
        os.setsid()
        fd=os.open("/dev/null",os.O_RDWR)
        for n in (0,1,2):os.dup2(fd,n)
        os.close(fd)
        while True:time.sleep(1)
Path(filename).write_text(json.dumps({"root":os.getpid(),"child":child}))
while True:time.sleep(1)
