"""Linux file identity and private runtime primitives. No network or DB operations."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat

held_lock_fds=set()

class FileSafetyError(ValueError):
    pass

def _deny():
    raise FileSafetyError("Unsafe or changed runtime file")

def _chain(path):
    path=Path(path)
    if not path.is_absolute() or ".." in path.parts or str(path)=="/":
        _deny()
    fds=[];names=[]
    try:
        fd=os.open("/",os.O_RDONLY|os.O_DIRECTORY);fds.append(fd)
        current=Path("/")
        for part in path.parts[1:-1]:
            fd=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            fds.append(fd);current=current/part;names.append((current,fd))
        yield path,fds[-1],names
    finally:
        for fd in reversed(fds):os.close(fd)
_chain=contextlib.contextmanager(_chain)

def _check_chain(names):
    try:
        for path,fd in names:
            a=os.fstat(fd);b=os.stat(path,follow_symlinks=False)
            if not stat.S_ISDIR(b.st_mode) or (a.st_dev,a.st_ino)!=(b.st_dev,b.st_ino):
                _deny()
    except OSError:
        _deny()

def secure_read(path, *, private=False, limit=16*1024*1024):
    """Read once from an anchored nofollow FD; reject mutation or path replacement."""
    try:
        with _chain(path) as (path,parent,names):
            fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=parent)
            try:
                before=os.fstat(fd)
                if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or before.st_size>limit:
                    _deny()
                if private and (stat.S_IMODE(before.st_mode)!=0o600 or before.st_uid!=os.getuid()):
                    _deny()
                data=bytearray()
                while True:
                    block=os.read(fd,min(65536,limit+1-len(data)))
                    if not block:break
                    data.extend(block)
                    if len(data)>limit:_deny()
                after=os.fstat(fd);visible=os.stat(path.name,dir_fd=parent,follow_symlinks=False)
                identity=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns,x.st_mode)
                if identity(before)!=identity(after) or identity(after)!=identity(visible):_deny()
                _check_chain(names)
                return bytes(data)
            finally:os.close(fd)
    except (OSError,ValueError):
        _deny()

class PinnedFile:
    """Content and pathname identity are revalidated, never silently reloaded."""
    def __init__(self,path,*,private=False):
        self.path=Path(path);self.private=private
        self.raw=secure_read(self.path,private=private)
        self.digest=hashlib.sha256(self.raw).hexdigest()
    def read_bytes(self):
        if secure_read(self.path,private=self.private)!=self.raw:_deny()
        return self.raw
    def read_text(self,encoding="utf-8"):
        return self.read_bytes().decode(encoding)
    def __fspath__(self):return str(self.path)
    def __str__(self):return str(self.path)

def private_directory(path):
    path=Path(path)
    with _chain(path/"anchor") as (_,fd,names):
        st=os.fstat(fd)
        if st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o700:_deny()
        _check_chain(names)
    return path

def atomic_json(directory,name,value):
    """Durable replacement; remove our unpublished temp on ordinary interruption."""
    directory=private_directory(directory)
    if Path(name).name!=name or name in ("",".",".."):_deny()
    with _chain(directory/name) as (_,parent,names):
        temp="."+name+"."+secrets.token_hex(16)
        fd=None
        try:
            fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=parent)
            with os.fdopen(fd,"w",encoding="utf-8") as stream:
                fd=None
                json.dump(value,stream,ensure_ascii=False)
                stream.write("\n");stream.flush();os.fsync(stream.fileno())
            _check_chain(names)
            os.replace(temp,name,src_dir_fd=parent,dst_dir_fd=parent)
            os.fsync(parent)
        finally:
            if fd is not None:os.close(fd)
            try:os.unlink(temp,dir_fd=parent)
            except FileNotFoundError:pass

@contextlib.contextmanager
def entry_lock(directory,kind):
    """Pin the lock DIRECTORY inode in a durable, protected cross-language registry."""
    directory=private_directory(directory)
    if kind not in ("daily","range","single"):_deny()
    target=directory/kind
    with _chain(directory/"anchor") as (_,rootfd,rootnames):
        fcntl.flock(rootfd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            registry=directory/".lock-identities.json"
            identities=json.loads(secure_read(registry,private=True)) if registry.exists() else {}
            if not isinstance(identities,dict):_deny()
            if kind not in identities:
                if target.exists():raise BlockingIOError("Unregistered lock directory")
                target.mkdir(mode=0o700)
                st=target.stat();identities[kind]=[st.st_dev,st.st_ino]
                atomic_json(directory,registry.name,identities)
            private_directory(target)
            st=target.stat()
            if identities[kind]!=[st.st_dev,st.st_ino]:
                raise BlockingIOError("Lock directory identity changed")
            with _chain(target/"anchor") as (_,fd,names):
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                fcntl.flock(rootfd,fcntl.LOCK_UN)
                held_lock_fds.add(fd)
                try:
                    _check_chain(rootnames+names)
                    yield lambda:_check_chain(rootnames+names)
                finally:
                    held_lock_fds.discard(fd);fcntl.flock(fd,fcntl.LOCK_UN)
        finally:
            fcntl.flock(rootfd,fcntl.LOCK_UN)
