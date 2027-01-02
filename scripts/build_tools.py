from contextlib import nullcontext
from functools import lru_cache
import hashlib
import io
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time
import zipfile

names={"rustc","rust-std","cargo","cargo-deny","node","pnpm","sccache"}


def unpack(data,dest):
    with zipfile.ZipFile(data) as z:
        seen=set()
        if len(z.filelist)>50000 or sum(i.file_size for i in z.filelist)>1024**3:
            raise ValueError()
        for item in z.filelist:
            name=item.filename.rstrip("/")
            if (name.lower() in seen or stat.S_ISLNK(item.external_attr>>16) or
                item.orig_filename!=item.filename or any(
                    not part or part.endswith((".", " ")) or re.search(r'[\\:*?"<>|\x00-\x1f]',part)
                    or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?",part)
                    for part in name.split("/"))):
                raise ValueError()
            seen.add(name.lower())
        z.extractall(dest)
        if os.name == "posix":
            for item in z.filelist:
                executable = (item.external_attr >> 16) & 0o111
                if item.create_system == 3 and not item.is_dir() and executable:
                    path = Path(dest) / item.filename
                    path.chmod(stat.S_IMODE(path.stat().st_mode) | executable)


def probe(command,root):
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR") if k in os.environ}
    env.update(PATH=str(root),HOME=str(root),USERPROFILE=str(root),CARGO_HOME=str(root),
               CARGO_NET_OFFLINE="true",TMP=str(root),TEMP=str(root),TMPDIR=str(root))
    return subprocess.run(command,cwd=root,env=env,stdin=subprocess.DEVNULL,
                          capture_output=True,timeout=10)


def epoch():
    return int(time.monotonic()//30)


@lru_cache(maxsize=32)
def cached_probe(command,digest,identity,window):
    with tempfile.TemporaryDirectory() as d:
        result=probe(command,Path(d))
    result.check_returncode()
    return result.stdout


def output(command,pin,root):
    if root is not None:
        result=probe(command,root)
        result.check_returncode()
        return result.stdout
    stat=command[0].stat()
    identity=(stat.st_dev,stat.st_ino,stat.st_mode,stat.st_mtime_ns,stat.st_ctime_ns)
    return cached_probe(tuple(command),pin["sha256"],identity,epoch())


verified={}


def matches(path,pin,name):
    if name not in ("node","cargo") or path.stat().st_size>128*1024*1024:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream,"sha256").hexdigest()==pin
    prior=verified.get(name)
    with path.open("rb") as stream:
        if prior and prior[0]==pin:
            return all(stream.read(len(block))==block for block in prior[1]) and not stream.read(1)
        digest=hashlib.sha256()
        blocks=[]
        while block:=stream.read(1024*1024):
            if len(blocks)==128:
                return False
            digest.update(block)
            blocks.append(block)
    if digest.hexdigest()!=pin:
        return False
    verified[name]=(pin,blocks)
    return True


def inspect(policy,owner,packet,matching=False,fail_fast=False):
    base=policy.get("owners",{}).get(owner)
    if not base:
        return {"error":"denied"},{}
    needs=packet.get("tools")
    if (set(packet)!={"op","key","tools"} or not isinstance(needs,dict) or
        not set(base)<=needs.keys()<=names or
        ("sccache" in needs and ("sccache" not in base or not {"rustc","cargo"}<=needs.keys())) or
        ("cargo-deny" in needs and "cargo" not in needs) or
        ("pnpm" in needs and "node" not in needs) or
        ("rust-std" in needs and "rustc" not in needs) or
        any(not isinstance(v,str) or not re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,4}){2}",v) for v in needs.values())):
        return {"error":"invalid"},{}
    paths={}
    results=[]
    reuse=matching and not {"cargo-deny","pnpm"} & needs.keys()
    with nullcontext() if reuse else tempfile.TemporaryDirectory() as d:
        root=None if reuse else Path(d)
        for name in ("cargo","rustc","rust-std","cargo-deny","node","pnpm","sccache"):
            if (matching or fail_fast) and results and results[-1]["status"]!="ready":
                break
            if name not in needs:
                continue
            row=dict(name=name,required=needs[name],status="broken")
            results.append(row)
            try:
                if name=="rust-std":
                    if "rustc" not in paths:
                        row["status"]="unverified"
                        continue
                    raw=output([paths["rustc"],"--print","target-libdir"],policy["pins"]["rustc"],root)
                    lib=Path(os.fsdecode(raw.strip()))
                    if not lib.is_absolute():
                        continue
                    if not any(p.is_file() and p.stat().st_size for p in lib.glob("libstd-*.rlib")):
                        row["status"]="missing"
                        continue
                    actual=needs["rustc"]
                else:
                    pin=policy["pins"].get(name)
                    path=Path(pin["path"]) if pin else None
                    if path and not path.is_absolute():
                        row["status"]="unverified"
                        continue
                    present=path and path.is_file()
                    if present:
                        if name in ("cargo-deny","pnpm"):
                            data=path.read_bytes()
                            valid=hashlib.sha256(data).hexdigest()==pin["sha256"]
                        else:
                            valid=matches(path,pin["sha256"],name)
                        if not valid:
                            row["status"]="unverified"
                            continue
                    if name=="cargo-deny":
                        if "cargo" not in paths:
                            row["status"]="unverified"
                            continue
                        if present:
                            plugin=root/("cargo-deny.exe" if os.name=="nt" else "cargo-deny")
                            plugin.write_bytes(data)
                            plugin.chmod(0o700)
                        r=probe([paths["cargo"],"deny","--version"],root)
                        row["resolution"]="cargo deny --version"
                        if not present:
                            row["status"]="missing" if r.returncode and b"no such command" in r.stderr else "unverified"
                            continue
                        if r.returncode:
                            continue
                        raw=r.stdout
                    elif present and name=="pnpm":
                        if "node" not in paths:
                            row["status"]="unverified"
                            continue
                        unpack(io.BytesIO(data),root/"pm")
                        raw=output([paths["node"],root/"pm/bin/pnpm.mjs","--version"],pin,root)
                    elif present:
                        raw=output([path,"--version"],pin,None if name=="node" else root)
                    else:
                        row["status"]="missing"
                        continue
                    prefix={"node":b"v","pnpm":b""}.get(name,name.encode()+b" ")
                    version=re.match(prefix+rb"([0-9]+\.[0-9]+\.[0-9]+)(?:\s|$)",raw)
                    if not version:
                        continue
                    actual=version[1].decode()
                row["actual"]=actual
                if actual!=needs[name] or actual!=base.get(name,actual):
                    row["status"]="incompatible"
                    continue
                row["status"]="ready"
                if name!="rust-std":
                    paths[name]=path
            except (OSError,subprocess.SubprocessError,zipfile.BadZipFile,ValueError):
                row["status"]="broken"
    for row in results:
        if row["status"]!="ready":
            row["action"]={"missing":"Provision the pinned tool","broken":"Check the version probe and runtime",
                           "incompatible":"Match the required and policy versions","unverified":"Verify digest and prerequisites"}[row["status"]]
    ready=all(row["status"]=="ready" for row in results)
    return dict(state="ready" if ready else "blocked",scope="build_worker",tools=results,
                reason=None if ready else "build_environment"),paths
