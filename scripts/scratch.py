import errno
import os
from pathlib import Path
import re
import shutil
import threading
import time


def contract(host,items,packet):
    conf=host.get("scratch",{})
    requested=packet.get("scratchMiB")
    if requested is None and "scratchMiB" not in packet:
        return {"error":"scratch_required"} if any(d in conf.get("builds",[]) for d in items) else {}
    if type(requested) is not int or requested<1:
        return {"error":"invalid_scratch"}
    if (len(items)!=1 or items[0] not in conf.get("builds",[]) or
        items[0] not in host.get("suites",{}) or not re.fullmatch("[a-f0-9]{64}",conf.get("probe",""))):
        return {"error":"scratch_unsupported"}
    if requested>min(64,conf.get("limitMiB",0)):
        return {"error":"scratch_insufficient"}
    return dict(scratchMiB=requested,probe=conf["probe"])


def fits(host,profile,items,plan):
    if not plan.get("scratchMiB"):
        return True
    store=Path(host["store"])
    try:
        total=sum((store/d).stat().st_size for d in [items[0],plan["probe"]])
    except OSError:
        return False
    return total+16384<=(profile["disk"]-plan["scratchMiB"])*1048576


class Space:
    def __init__(self,root,mib):
        self.root=root
        self.limit=mib*1048576
        self.peak=0
        self.issue=None
        self.trace=[]
        self.probe=None
        self.ready=False

    def __enter__(self):
        self.start_time=time.monotonic()
        self.root.mkdir(mode=0o700)
        return self

    def __exit__(self,*args):
        shutil.rmtree(self.root)

    def env(self):
        return {k:str(self.root) for k in ("TEMP","TMP","TMPDIR","TITAN_TEMP")}

    def charge(self,path):
        if path.is_dir():
            return 4096
        return max(4096,(path.stat().st_size+4095)//4096*4096)

    def resolve(self,relative,allow_root=False):
        parts=relative.split("/") if relative else []
        if (len(parts)>24 or len(relative)>500 or (not parts and not allow_root) or
            any(not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}",s) or s.endswith(".")
                or re.fullmatch(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?",s) for s in parts)):
            raise ValueError()
        path=self.root
        missing=0
        for part in parts:
            path=path/part
            if path.is_symlink() or (hasattr(path,"is_junction") and path.is_junction()):
                raise ValueError()
            if not path.exists():
                missing+=1
        return path,missing

    def apply(self,op,relative,data):
        path,missing=self.resolve(relative,op=="list")
        if op=="rename":
            dest,_=self.resolve(data.decode("ascii"))
            if path.is_dir():
                if dest.exists():
                    raise ValueError()
                for entry in path.rglob("*"):
                    self.resolve((dest/entry.relative_to(path)).relative_to(self.root).as_posix())
            os.replace(path,dest)
        elif op in ("mkdir","write"):
            used=sum(self.charge(p) for p in self.root.rglob("*"))
            extra=4096*missing
            if op=="write":
                extra=max(4096,(len(data)+4095)//4096*4096)-(0 if missing else self.charge(path))
            if used+extra>self.limit:
                raise OSError(errno.ENOSPC,"scratch quota")
            self.peak=max(self.peak,used+extra)
            if op=="mkdir":
                path.mkdir(mode=0o700,parents=True,exist_ok=True)
            else:
                path.write_bytes(data)
        elif op=="read":
            return path.read_bytes()
        elif op=="list":
            return "".join(("d" if p.is_dir() else "f")+p.name+"\n" for p in path.iterdir()).encode()
        elif op=="remove":
            shutil.rmtree(path)
        elif op=="unlink":
            path.unlink()
        else:
            raise ValueError()
        return b""

    def serve(self,requests,replies):
        with requests,replies:
            while line:=requests.readline(1024):
                if not line.startswith(b"TS1 "):
                    continue
                try:
                    _,op,size,path=line[:-1].decode("ascii").split(" ",3)
                    size=int(size)
                    limit={"write":1048576,"rename":500}.get(op,0)
                    if not line.endswith(b"\n") or not 0<=size<=limit:
                        return
                    data=requests.read(size)
                    if len(data)!=size:
                        return
                    result=self.apply(op,path,data)
                    if not self.ready:
                        self.trace.append(op)
                    reply=str(len(result)).encode()+b"\n"+result
                except FileNotFoundError:
                    reply=b"missing\n"
                except (OSError,ValueError) as exc:
                    quota=getattr(exc,"errno",None)==errno.ENOSPC
                    self.issue="scratch_quota" if quota else "scratch_denied"
                    reply=b"quota\n" if quota else b"denied\n"
                try:
                    replies.write(reply)
                    replies.flush()
                except BrokenPipeError:
                    return

    def start(self,requests,replies):
        worker=threading.Thread(target=self.serve,args=(requests,replies))
        worker.start()
        return worker

    def confirm(self,code):
        self.probe_ms=round(1000*(time.monotonic()-self.start_time))
        traces=(["mkdir","write","read","unlink","remove"],
                ["mkdir","write","write","rename","read","unlink","remove"])
        self.ready=(code==0 and self.trace in traces
                    and not self.issue and not any(self.root.iterdir()))
        if not self.ready:
            self.issue="scratch_preflight"
        return self.ready
