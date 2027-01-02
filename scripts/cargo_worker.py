from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import controller


def digest(path,size=None):
    if size is not None and size<=65536:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def artifact(path,size,prior):
    with path.open("rb") as stream:
        if prior is not None:
            for start in range(0,len(prior),1048576):
                if stream.read(1048576)!=prior[start:start+1048576]:
                    raise ValueError("artifact changed")
            if stream.read(1):
                raise ValueError("artifact changed")
            return prior
        data=stream.read(size+1)
        if len(data)!=size:
            raise ValueError("artifact changed")
        return data


def snapshot(root,*,target=False,previous=None):
    if root.is_symlink() or getattr(root,"is_junction",lambda:False)():
        raise ValueError("linked root")
    files={}
    links={}
    for base,dirs,names in os.walk(root,onerror=fail):
        for name in dirs:
            path=Path(base)/name
            if path.is_symlink() or getattr(path,"is_junction",lambda:False)():
                raise ValueError("linked input")
        for name in names:
            path=Path(base)/name
            info=path.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("invalid input")
            if info.st_nlink>1 and info.st_ino:
                path=links.setdefault((info.st_dev,info.st_ino),path)
            files.setdefault(path,(info.st_size,[]))[1].append(os.path.relpath(os.path.join(base,name),root))
    result={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending={}
        budget=64*1024*1024
        for path,(size,names) in files.items():
            if size<=65536:
                continue
            prior=previous.get(names[0]) if previous is not None else None
            if target and (isinstance(prior,bytes) or previous is None and size<=budget):
                pending[path]=pool.submit(artifact,path,size,prior)
                budget-=size
            else:
                pending[path]=pool.submit(digest,path,size)
        for path,(size,names) in files.items():
            if path not in pending:
                result.update(dict.fromkeys(names,digest(path,size)))
        for path,task in pending.items():
            result.update(dict.fromkeys(files[path][1],task.result()))
    return result


def fail(error):
    raise error


def run(binary,config,actor,source,keys):
    policy=json.loads(config.read_text())
    owner=policy["actors"][actor]
    tools=policy["buildTools"]["owners"][owner]
    if not {"rustc","cargo"}<=tools.keys() or not policy["controller"]["workers"]:
        raise ValueError("missing native worker")
    identity=digest(binary)
    inputs=snapshot(source)
    if not {"Cargo.toml","Cargo.lock"}<=inputs.keys():
        raise ValueError("missing locked workspace")
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=1) as checks:
        target=Path(tmp).resolve()
        previous=None
        artifacts=None

        def execute(paths):
            nonlocal previous,artifacts
            if previous is not None:
                current=checks.submit(snapshot,target,target=True,previous=artifacts)
            if (json.loads(config.read_text())!=policy or digest(binary)!=identity or snapshot(source)!=inputs
                or previous is not None and (previous!=paths or current.result()!=artifacts)):
                raise ValueError("environment changed")
            env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR","COMSPEC","TEMP","TMP","TMPDIR","PATH",
                 "HOME","USERPROFILE","CARGO_HOME","LIB","INCLUDE","LIBPATH","PATHEXT",
                 "PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMW6432","PROGRAMDATA") if k in os.environ}
            env.update(PATH=str(paths["rustc"].parent)+os.pathsep+env["PATH"],CARGO_NET_OFFLINE="true",
                       CARGO_INCREMENTAL="0",RUSTUP_AUTO_INSTALL="0")
            if policy["buildTools"].get("testDebug")=="line-tables-only":
                env["CARGO_PROFILE_TEST_DEBUG"]="line-tables-only"
            result=subprocess.run([binary,"cargo-test",paths["cargo"],paths["rustc"],target],
                                  cwd=source,env=env,stdin=subprocess.DEVNULL)
            warm=previous is not None
            if result.returncode==0 and not warm and index+1<len(keys):
                artifacts=snapshot(target,target=True)
                previous=paths
            return dict(exit=result.returncode,reused=warm)

        for index,key in enumerate(keys):
            packet=dict(op="work.build-preflight",key=key,tools=tools)
            report=controller.build_job(config,actor,packet,execute)
            if "output" not in report:
                return 1
            out=report["output"]
            print("CARGO_JOB",json.dumps(dict(key=key,**out)),flush=True)
            if out["exit"]:
                return out["exit"]
    return 0


if __name__=="__main__":
    binary,config,actor,source,*keys=sys.argv[1:]
    if not keys:
        raise ValueError("missing job key")
    sys.exit(run(Path(binary).resolve(),Path(config).resolve(),actor,Path(source).resolve(),keys))
