import argparse
from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import tempfile
import time
import uuid

import controller


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def key(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


class Busy(Exception):
    pass


@contextmanager
def claim(root,name):
    lock=root/(name+".lock")
    try:
        lock.mkdir()
    except FileExistsError:
        raise Busy()
    uncertain=False
    try:
        yield root/name
    except subprocess.TimeoutExpired:
        uncertain=True
        raise
    finally:
        if not uncertain:
            lock.rmdir()


def snapshot(source,workspace):
    files={}
    for base,dirs,names in os.walk(source,onerror=raise_error):
        for name in dirs+names:
            path=Path(base)/name
            info=path.lstat()
            if path.is_symlink() or getattr(info,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError()
            relative=path.relative_to(source)
            dest=workspace/relative
            if stat.S_ISDIR(info.st_mode):
                dest.mkdir()
                files[relative.as_posix()]=None
            elif stat.S_ISREG(info.st_mode):
                shutil.copy(path,dest)
                files[relative.as_posix()]=[info.st_mode,digest(dest)]
            else:
                raise ValueError()
    return files


def restore_times(workspace,files,target):
    ledger=target/"source-times.json"
    previous=json.loads(ledger.read_text()) if ledger.exists() else {}
    current={}
    for name,identity in files.items():
        if identity is None:
            continue
        path=workspace/name
        prior=previous.get(name)
        if prior and prior[0]==identity:
            os.utime(path,ns=(prior[1],prior[1]))
        current[name]=[identity,path.stat().st_mtime_ns]
    pending=target/"source-times.tmp"
    pending.write_text(json.dumps(current))
    pending.replace(ledger)


def raise_error(error):
    raise error


def compile_test(paths,plan,workspace,target):
    cmd=[paths["cargo"],"test","--frozen","--no-run","--message-format=json",
         "--target-dir",target,"--target",plan["target"],"--package",plan["package"]]
    cmd+=["--test",plan["test"]] if "test" in plan else ["--lib"]
    if plan.get("features"):
        cmd+=["--features",",".join(plan["features"])]
    env=dict(plan["env"],RUSTC=str(paths["rustc"]),CARGO_INCREMENTAL="0",CARGO_NET_OFFLINE="true")
    for name in ("TEMP","TMP","TMPDIR","HOME","USERPROFILE"):
        env.setdefault(name,str(workspace.parent))
    env.setdefault("CARGO_HOME",str(workspace.parent/"cargo"))
    result=subprocess.run(cmd,cwd=workspace,env=env,stdin=subprocess.DEVNULL,
                          capture_output=True,timeout=plan.get("timeoutSeconds",900),check=True)
    messages=[json.loads(line) for line in result.stdout.splitlines()]
    out,=[Path(m["executable"]) for m in messages if m.get("reason")=="compiler-artifact"
          and m.get("executable") and m["profile"]["test"]]
    if not out.resolve().is_relative_to(target.resolve()) or not out.is_file():
        raise ValueError()
    return out,sum(m.get("fresh",False) for m in messages if m.get("reason")=="compiler-artifact")


def executable(path):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    if os.name=="nt":
        return os.access(path,os.R_OK)
    return os.access(path,os.X_OK) and not info.st_mode&(stat.S_ISUID|stat.S_ISGID)


def install(path,store):
    expected=path.name
    if path.is_symlink() or not path.is_file() or digest(path)!=expected:
        return dict(reason="integrity")
    if not executable(path):
        return dict(reason="permissions")
    final=store/expected
    if not final.exists():
        with tempfile.TemporaryDirectory(dir=store) as tmp:
            copy=Path(tmp)/expected
            shutil.copy(path,copy)
            if digest(copy)!=expected:
                return dict(reason="integrity")
            copy.replace(final)
    if final.is_symlink() or digest(final)!=expected:
        return dict(reason="integrity")
    if not executable(final):
        return dict(reason="permissions")
    return dict(digest=expected)


def reuse(entry,store):
    if entry.is_symlink() or not entry.is_dir():
        return dict(reason="integrity")
    binding=entry/"binding"
    files=[item for item in entry.iterdir() if item!=binding]
    if (len(files)!=1 or binding.is_symlink() or not binding.is_file()
        or binding.stat().st_size!=129 or binding.read_bytes()!=f"{entry.name}:{files[0].name}".encode()):
        return dict(reason="integrity")
    result=install(files[0],store)
    if "digest" in result:
        result["binary"]="hit"
    return result


def prepare(owner,plan,paths,store,binaries,dependencies,imported=None):
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        root=Path(tmp)
        workspace=root/"source"
        workspace.mkdir()
        files=snapshot(Path(plan["source"]),workspace)
        source=key(files)
        settings={k:v for k,v in plan.items() if k not in ("source","binaries","dependencies")}
        group=key([1,owner,plan["image"],platform.system(),platform.machine(),settings,
                   {k:digest(v) for k,v in paths.items()},digest(workspace/"Cargo.lock")])
        target=root/"target"
        identity=key([2,group,source])
        if imported:
            if not binaries or imported[0]!=identity:
                return dict(reason="incompatible")
            result=install(imported[1],store)
            if "digest" in result:
                result.update(binary="hit",input=identity,compileMs=0)
            return result
        try:
            if binaries:
                shared=Path(plan["binaries"])
                shared.mkdir(parents=True,exist_ok=True)
                entry=shared/identity
                if entry.exists():
                    return reuse(entry,store)
                stack.enter_context(claim(shared,entry.name))
                if entry.exists():
                    return reuse(entry,store)
            if dependencies:
                local=Path(plan["dependencies"])
                local.mkdir(parents=True,exist_ok=True)
                target=stack.enter_context(claim(local,group))
        except Busy:
            return dict(reason="busy")
        target.mkdir(exist_ok=True)
        if dependencies:
            restore_times(workspace,files,target)
        start=time.perf_counter()
        output,fresh=compile_test(paths,plan,workspace,target)
        if not executable(output):
            return dict(reason="permissions")
        elapsed=round((time.perf_counter()-start)*1000,2)
        name=digest(output)
        if binaries:
            with tempfile.TemporaryDirectory(dir=shared) as tmpdir:
                stage=Path(tmpdir)/"publish"
                stage.mkdir()
                shutil.copy(output,stage/name)
                if digest(stage/name)!=name:
                    return dict(reason="integrity")
                (stage/"binding").write_bytes(f"{identity}:{name}".encode())
                stage.rename(entry)
            artifact=entry/name
        else:
            artifact=root/name
            shutil.copy(output,artifact)
        return dict(install(artifact,store),binary="miss" if binaries else "off",
                    dependencies=dependencies,freshArtifacts=fresh,input=identity,compileMs=elapsed)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("config",type=Path)
    parser.add_argument("actor")
    parser.add_argument("--binaries",action="store_true")
    parser.add_argument("--dependencies",action="store_true")
    args=parser.parse_args()
    host=json.loads(args.config.read_text())
    owner=host["actors"].get(args.actor)
    plan=host.get("rustTests",{}).get(owner)
    tools=host.get("buildTools",{}).get("owners",{}).get(owner,{})
    if not plan or not {"cargo","rustc","rust-std"}<=tools.keys():
        print(json.dumps(dict(reason="disabled")))
        return 1
    packet=dict(op="work.build-preflight",key=uuid.uuid4().hex,tools=tools)
    def run(paths):
        if json.loads(args.config.read_text())!=host:
            return dict(reason="stale")
        try:
            return prepare(owner,plan,paths,Path(host["store"]),args.binaries,args.dependencies)
        except (KeyError,ValueError,OSError,subprocess.CalledProcessError):
            return dict(reason="build_failed")
    try:
        report=controller.build_job(args.config,args.actor,packet,run)
    except subprocess.TimeoutExpired:
        print(json.dumps(dict(reason="uncertain")))
        return 1
    output=report.get("output",report)
    print(json.dumps(output))
    return 0 if "digest" in output else 1


if __name__=="__main__":
    raise SystemExit(main())
