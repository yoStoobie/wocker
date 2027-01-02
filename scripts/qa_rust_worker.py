import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

import rust_cache as cache


def publish(path,result):
    chunks=[]
    files=[]
    with path.open("rb") as f:
        while data:=f.read(24*1024*1024):
            name=f"qa-output-{len(files):06}.bin"
            part=Path("artifacts")/name
            part.write_bytes(data)
            chunks.append(name)
            files.append(dict(name=name,path=part.as_posix(),sha256=cache.digest(part),size=len(data)))
    output=dict(size=path.stat().st_size,sha256=result["digest"],chunks=chunks)
    manifest=dict(version=1,files=files,outputs={"test":output},identity=result["input"])
    Path("artifacts/rust-output.json").write_text(json.dumps(manifest))


def execute(bundle,root):
    settings=json.loads((bundle/"job.json").read_text())
    owner=settings["owner"]
    tools=dict.fromkeys(["cargo","rustc","rust-std"],settings["version"])
    pins={}
    for name in ("cargo","rustc"):
        path=subprocess.check_output(["rustup","which",name],text=True).strip()
        pins[name]=dict(path=path,sha256=settings["pins"][name])
    policy=dict(controller={"enabled":True},actors={"qa":owner},
                buildTools=dict(owners={owner:tools},pins=pins))
    config=root/"policy.json"
    config.write_text(json.dumps(policy))
    packet=dict(op="work.build-preflight",key=uuid.uuid4().hex,tools=tools)
    plan=settings["plan"]
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR","PROGRAMFILES","PROGRAMFILES(X86)",
         "PROGRAMW6432","SYSTEMDRIVE","COMSPEC","PATHEXT") if k in os.environ}
    env["PATH"]=str(Path(env["SYSTEMROOT"])/"System32")
    plan.update(source=str(bundle/"source"),binaries=str(root/"publish"),
                dependencies=str(Path("target/qa-cargo").resolve()),env=env)
    imported=None
    if "digest" in settings:
        imported=(settings["identity"],bundle/settings["digest"])
    store=root/"store"
    store.mkdir()
    def run(paths):
        return cache.prepare(owner,plan,paths,store,settings["binaries"],settings["dependencies"],imported)
    start=time.perf_counter()
    report=cache.controller.build_job(config,"qa",packet,run)
    result=report.get("output",report)
    result["prepareMs"]=round((time.perf_counter()-start)*1000,2)
    print(json.dumps(result),flush=True)
    if "digest" not in result:
        return 1
    binary=store/result["digest"]
    if settings["binaries"] and not imported:
        publish(binary,result)
    if settings.get("run"):
        if result["digest"]!=settings["digest"]:
            return 1
        executable=root/"approved.exe"
        shutil.copy(binary,executable)
        if cache.digest(executable)!=settings["digest"]:
            return 1
        subprocess.run([executable],cwd=root,stdin=subprocess.DEVNULL,check=True,timeout=120)
    return 0


if __name__=="__main__":
    Path("artifacts").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        sys.exit(execute(Path(sys.argv[1]),Path(d)))
