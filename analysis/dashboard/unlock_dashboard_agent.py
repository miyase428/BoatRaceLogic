"""Opt-in foreground unlock helper; never starts agents or writes credentials.

Not executed by synchronization or systemd. Setup/storage remains a separate task.
"""
import argparse
import os
from pathlib import Path
import stat
import sys
from dashboard_runtime import configure
from dashboard_settings import _path

def unlock_request(config, *, interactive):
    if not interactive:
        raise RuntimeError("Unlock requires an explicitly opened interactive terminal")
    agent=config["ssh"]["agent_socket"]
    if agent is None:raise RuntimeError("This configuration does not use an SSH agent")
    agent=_path(agent);key=_path(config["ssh"]["identity_file"])
    for directory in (agent.parent,key.parent):
        st=directory.stat()
        if st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o700:
            raise RuntimeError("Unsafe authentication directory")
    st=agent.stat()
    if not stat.S_ISSOCK(st.st_mode) or st.st_uid!=os.getuid():
        raise RuntimeError("Agent is not available; restore its approved configuration")
    st=key.stat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o600:
        raise RuntimeError("Unsafe identity reference")
    command=Path(config["executables"]["ssh"]).with_name("ssh-add")
    _path(str(command))
    if not command.is_file():raise RuntimeError("Approved ssh-add executable unavailable")
    env=os.environ.copy();env["SSH_AUTH_SOCK"]=str(agent)
    return [str(command),str(key)],env

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--config",required=True)
    p.add_argument("--unlock",action="store_true")
    a=p.parse_args()
    if not a.unlock:p.error("Explicit --unlock is required")
    config,paths,path=configure(a.config)
    command,env=unlock_request(config,interactive=sys.stdin.isatty() and sys.stdout.isatty())
    # Replace the foreground process; no background process or credential file.
    os.execve(command[0],command,env)
if __name__=="__main__":
    try:main()
    except Exception as e:
        print("Unlock stopped: "+type(e).__name__,file=sys.stderr);raise SystemExit(1)
