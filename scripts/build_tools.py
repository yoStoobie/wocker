import hashlib
import io
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile
import stat

names={"rustc","rust-std","cargo","cargo-deny","node","pnpm"}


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


def inspect(policy,owner,packet):
    base=policy.get("owners",{}).get(owner)
    if not base:
        return {"error":"denied"},{}
    needs=packet.get("tools")
    if (set(packet)!={"op","key","tools"} or not isinstance(needs,dict) or
        not set(base)<=needs.keys()<=names or
        ("cargo-deny" in needs and "cargo" not in needs) or
        ("pnpm" in needs and "node" not in needs) or
        ("rust-std" in needs and "rustc" not in needs) or
        any(not isinstance(v,str) or not re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,4}){2}",v) for v in needs.values())):
        return {"error":"invalid"},{}
    paths={}
    results=[]
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        for name in ("cargo","rustc","rust-std","cargo-deny","node","pnpm"):
            if name not in needs:
                continue
            row=dict(name=name,required=needs[name],status="broken")
            results.append(row)
            try:
                if name=="rust-std":
                    if "rustc" not in paths:
                        row["status"]="unverified"
                        continue
                    r=probe([paths["rustc"],"--print","target-libdir"],root)
                    lib=Path(os.fsdecode(r.stdout.strip()))
                    if r.returncode or not lib.is_absolute():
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
                        data=path.read_bytes()
                        if hashlib.sha256(data).hexdigest()!=pin["sha256"]:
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
                    elif present and name=="pnpm":
                        if "node" not in paths:
                            row["status"]="unverified"
                            continue
                        unpack(io.BytesIO(data),root/"pm")
                        r=probe([paths["node"],root/"pm/bin/pnpm.mjs","--version"],root)
                    elif present:
                        r=probe([path,"--version"],root)
                    else:
                        row["status"]="missing"
                        continue
                    prefix={"node":b"v","pnpm":b""}.get(name,name.encode()+b" ")
                    version=re.match(prefix+rb"([0-9]+\.[0-9]+\.[0-9]+)(?:\s|$)",r.stdout)
                    if r.returncode or not version:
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
