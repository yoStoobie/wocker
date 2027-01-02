from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))


def linux_run(exe, memory, state, args=(), times=None, space=None):
    import preflight
    import subprocess
    import threading

    if space and exe!=space.probe:
        code,_=linux_run(space.probe,memory,state,space=space)
        if not space.confirm(code):
            return 125,b""
    channel=subprocess.PIPE if space else subprocess.DEVNULL
    env={"TITAN_STATE":state}
    if space:
        env.update(space.env())
    process = subprocess.Popen([sys.executable,"-I","-S",str(Path(__file__).with_name("native_linux.py")),str(exe),str(memory),*args],
                               cwd=exe.parent,env=env,stdin=channel,
                               stdout=subprocess.PIPE,stderr=channel,start_new_session=True)
    if space:
        worker=space.start(process.stderr,process.stdin)
    output = bytearray()

    def collect():
        if preflight.collect(process.stdout,output,times):
            process.kill()

    reader = threading.Thread(target=collect)
    reader.start()
    deadline=threading.Timer(15,process.kill)
    deadline.start()
    try:
        process.wait()
    finally:
        deadline.cancel()
        deadline.join()
    reader.join()
    if space:
        worker.join()
    process.stdout.close()
    return process.returncode, bytes(output)


def stage(host, job, directory, filename="payload.exe"):
    import hashlib
    import shutil

    digest = job["build"]
    if not re.fullmatch("[0-9a-f]{64}",digest):
        raise ValueError()
    source = Path(host["store"])/digest
    target = directory/filename
    limit=job["spec"]["disk"]*1048576-16384
    if source.is_symlink() or not source.is_file() or source.stat().st_size>limit:
        raise ValueError()
    dst=target.open("x+b")
    try:
        with dst, source.open("rb") as src:
            shutil.copyfileobj(src,dst,1024*1024)
            if dst.tell()>limit:
                raise ValueError()
            dst.seek(0)
            if hashlib.file_digest(dst,"sha256").hexdigest()!=digest:
                raise ValueError()
        if os.name!="nt":
            target.chmod(0o500)
    except (OSError,ValueError):
        target.unlink()
        raise
    return target


def verify_lease(host,job):
    import sqlite3
    db=sqlite3.connect(Path(host["db"]).resolve().as_uri()+"?mode=ro",uri=True)
    try:
        record,action=db.execute("SELECT record,(SELECT operation FROM transitions WHERE ticket=d.ticket ORDER BY id DESC LIMIT 1) FROM desktops d WHERE ticket=? AND state='pending'",(job["ticket"],)).fetchone()
    finally:
        db.close()
    lease=json.loads(record)
    if (any(job[k]!=v for k,v in lease.items()) or action!=job["action"] or
        job["proof"][:3]!=[lease["ticket"],lease["seq"],action] or
        host["root"]!=lease["binding"]["root"] or host["runtime"]!=lease["binding"]["runtime"]):
        raise ValueError()
    if action!="destroy":
        actor=lease["controller"]
        now=time.time()*1000
        if (host["actors"].get(actor)!=lease["owner"] or now>=lease["expires"] or
            now>=host.get("expires",{}).get(actor,lease["expires"]) or
            lease["spec"]["fixed"]["digest"] not in host["allowed"][lease["owner"]]):
            raise ValueError()


def pristine(folder,state,fixed):
    expected={state,folder/"payload.exe"} if fixed else {state}
    if folder.is_symlink() or state.is_symlink() or not state.is_file() or state.stat().st_size or set(folder.iterdir())!=expected:
        raise RuntimeError("workspace not clean")


def execute(job):
    host = json.loads(Path(job["config"]).read_text())
    if not re.fullmatch("titan-[a-f0-9]{24}",job["name"]):
        raise ValueError()
    root = Path(host["root"])
    fixed=job["spec"].get("fixed")
    if fixed:
        import hashlib
        import subprocess
        verify_lease(host,job)
        if sys.platform!="linux" or os.geteuid()==0:
            return {"unsupported":True}
        if job["action"]=="create" and subprocess.run(
            [sys.executable,"-I",str(Path(__file__).with_name("native_linux.py")),"--qualify"],
            capture_output=True,timeout=5).returncode:
            return {"unsupported":True}
    if not root.is_absolute() or root.is_symlink():
        raise ValueError()
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    folder = root/job["name"]
    action = job["action"]
    spec = job["spec"]
    if spec["gpu"] or sys.platform not in ("linux","win32") or (os.name!="nt" and os.geteuid()==0):
        return {"unsupported":True}
    if spec["mode"]=="desktop":
        if sys.platform!="linux":
            return {"unsupported":True}
        from private_display import desktop
        return desktop(host,job,folder,stage)
    if action=="create":
        folder.mkdir(mode=0o700)
        (folder/"state").write_bytes(b"")
        if fixed:
            stage(host,dict(job,build=fixed["digest"]),folder)
    if fixed and action=="destroy":
        if folder.is_symlink():
            raise ValueError()
        if folder.exists():
            (folder/"payload.exe").unlink(missing_ok=True)
            (folder/"state").unlink(missing_ok=True)
            folder.rmdir()
        return {"ok":True}
    if folder.is_symlink() or not (folder/"state").is_file():
        raise RuntimeError()
    state = folder/"state"
    if not job["volume"]:
        pristine(folder,state,fixed)
    if action in ("create","resume","probe"):
        return {"ok":True,"interactive":False,"gpu":False,"backend":"appcontainer" if os.name=="nt" else "landlock"}
    if action=="run":
        import preflight
        import scratch

        start = time.monotonic()
        if sys.platform=="linux":
            import resource
            prior=resource.getrusage(resource.RUSAGE_CHILDREN)
        names=None if fixed else host.get("suites",{}).get(job["build"])
        target=job.get("input","")
        if target and not names:
            raise ValueError()
        space=None
        if target!="inventory":
            params=json.loads(target) if target.startswith("{") else {}
            if scratch.contract(host,[job["build"]],params).get("error"):
                raise ValueError()
            if params:
                if (job["volume"] or params.get("probe")!=host["scratch"]["probe"] or
                    not scratch.fits(host,spec,[job["build"]],params)):
                    raise ValueError()
                target=json.dumps(params["cases"])
                space=scratch.Space(folder/"scratch",params["scratchMiB"])
        args,expected=preflight.arguments(names,target) if names else ([],[])
        times=[] if names else None
        if fixed:
            exe=folder/"payload.exe"
            if job["build"]!=fixed["digest"] or exe.is_symlink():
                raise ValueError()
            with exe.open("rb") as file:
                if hashlib.file_digest(file,"sha256").hexdigest()!=job["build"]:
                    raise ValueError()
            verify_lease(host,job)
        else:
            exe = stage(host,job,folder)
        try:
            launch = linux_run
            if os.name=="nt":
                from native_windows import windows_run
                launch = windows_run
            began=time.perf_counter_ns()
            with space if space else nullcontext():
                if space:
                    space.probe=stage(host,dict(job,build=params["probe"]),folder,"probe.exe")
                try:
                    code,data=launch(exe,job["charge"],state.read_text(encoding="utf8"),args,times,space)
                finally:
                    if space:
                        space.probe.unlink()
        finally:
            if not fixed:
                exe.unlink()
        if not job["volume"]:
            pristine(folder,state,fixed)
        if len(data)>(32768 if names else 8192) or b"\0" in data:
            code,data=125,b""
        text=data.decode("utf8",errors="replace")
        verification={}
        if space:
            verification.update(scratchReady=space.ready,scratchPeakBytes=space.peak,scratchProbeMs=space.probe_ms)
        if names:
            text=text.replace("\r\n","\n")
            if target=="inventory":
                verified=code==0 and preflight.inventory(names,text)
                text=""
            else:
                verified=code==0 and len(times)==len(expected) and preflight.complete(expected,len(names),text)
                if not verified:
                    verification["failure"]=(space.issue if space and space.issue else preflight.failure(expected,len(names),text,code))
                if verified:
                    verification["completionUs"]=[(t-began)//1000 for t in times]
            verification["verified"]=verified
            if not verified and code==0:
                code=125
        if code==0 and job["volume"]:
            with (folder/"new").open("wb") as saved:
                saved.write(text.encode("utf8"))
                saved.flush()
                os.fsync(saved.fileno())
            (folder/"new").replace(state)
        result={"ok":True,"exit":code,"result":text,"elapsedMs":round(1000*(time.monotonic()-start))}
        result.update(verification)
        if sys.platform=="linux":
            usage=resource.getrusage(resource.RUSAGE_CHILDREN)
            result.update(peakRssKiB=usage.ru_maxrss,cpuMs=round((usage.ru_utime+usage.ru_stime-prior.ru_utime-prior.ru_stime)*1000))
        return result
    if action in ("burst","reclaim"):
        return {"ok":True,"confirmedMiB":spec["floor" if action=="reclaim" else "ram"]}
    if action=="stop" and job["volume"]:
        return {"ok":True}
    if action=="destroy" and not job["volume"]:
        state.unlink()
        folder.rmdir()
        return {"ok":True}
    raise ValueError()


if __name__=="__main__":
    if sys.argv[1:]==["--stream"]:
        while line:=sys.stdin.buffer.readline(131074):
            if len(line)>131073 or not line.endswith(b"\n"):
                raise ValueError()
            job=json.loads(line)
            if job.get("binding"):
                raise ValueError()
            print(json.dumps(execute(job)),flush=True)
    else:
        job=json.load(sys.stdin)
        reply=execute(job)
        if job.get("binding"):
            reply["proof"]=job["proof"]
        print(json.dumps(reply))
