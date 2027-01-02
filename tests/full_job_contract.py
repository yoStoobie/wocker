import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile
from unittest.mock import patch

sys.path.insert(0,str(Path("scripts").resolve()))
import build_tools
import controller
import full_job


def check_requirements(config,recipe):
    packet=dict(key=recipe,recipe=recipe,op="work.job-preflight")
    pre=controller.request(None,config,"runner",packet)
    expected="linker_missing" if sys.platform=="win32" else "pnpm_store_empty"
    assert pre["reason"]==expected and pre["starts"]==0,pre
    blocked=controller.request(None,config,"runner",dict(packet,op="work.job"))
    assert blocked["reason"]==expected and blocked["output"]["starts"]==0,blocked
    print("BLOCKED",recipe,expected,0,flush=True)


def check_browser(pin,paths):
    with tempfile.TemporaryDirectory() as d:
        root=Path(d).resolve()
        assert full_job.prerequisites(root,paths,{"browser":dict(pin,sha256="0"*64)})=="browser_unverified"
        assert full_job.prerequisites(root,paths,{"browser":pin}) is None
        env=full_job.environment(root,paths,{"browser":pin})
        for var,leaf in (("LOCALAPPDATA","AppData/Local"),("APPDATA","AppData/Roaming"),("TEMP","tmp")):
            assert Path(env[var])==root/"home"/leaf and Path(env[var]).is_dir()
        assert env["VEGA_SMOKE_BROWSER"]==pin["path"] and "TITAN_SECRET" not in env


def check_deny(root,paths,job):
    assert full_job.prerequisites(root,paths,dict(job,advisoryRevision="0"*40))=="advisory_database"
    assert full_job.prerequisites(root,paths,dict(job,denyShim=dict(job["denyShim"],sha256="0"*64)))=="deny_unverified"
    if sys.platform=="win32":
        assert full_job.prerequisites(root,paths,dict(job,git=dict(job["git"],sha256="0"*64)))=="git_unverified"
    assert full_job.prerequisites(root,paths,job) is None
    env=full_job.environment(root,paths,job)
    def cargo(*args):
        return subprocess.run([paths["cargo"],"deny",*args],env=env,cwd=root/"src",
                              capture_output=True,timeout=300)
    assert cargo("fetch").returncode==2
    result=cargo("--locked","check")
    print("AUDIT",result.returncode,flush=True)
    assert result.returncode==0


def check_sdk(policy,paths):
    with tempfile.TemporaryDirectory() as d:
        root=Path(d).resolve()
        job=dict(msvc=policy,linkProbe=True)
        bad=dict(policy,kernel="0"*64)
        assert full_job.prerequisites(root,paths,dict(job,msvc=bad))=="sdk_unverified"
        assert full_job.prerequisites(root,paths,job) is None
        env=full_job.environment(root,paths,job)
        assert "TITAN_SECRET" not in env
        src=root/"main.c"
        src.write_text("#include <windows.h>\nint main(void){return GetCurrentProcessId()==0;}\n")
        compiler=Path(policy["vc"])/"bin/Hostx64/x64/cl.exe"
        subprocess.run([compiler,"/nologo",src],env=env,cwd=root,timeout=45,check=True)
        assert (root/"main.exe").is_file()
        print("SDK verified",flush=True)


def check_seed():
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        job=dict(pnpmStore=True,cacheFiles=["pnpm/v11/index.db"])
        content=root/"deps/pnpm/v11/files/00/blob"
        content.parent.mkdir(parents=True)
        content.write_bytes(b"fixture")
        assert full_job.prerequisites(root,{"pnpm":True},job)=="cache_file_missing"
        (root/"deps/pnpm/v11/index.db").write_bytes(b"index")
        assert full_job.prerequisites(root,{"pnpm":True},job) is None


def check_store(pins):
    with tempfile.TemporaryDirectory() as d:
        root=Path(d).resolve()
        paths={k:Path(v["path"]) for k,v in pins.items()}
        for name,path in paths.items():
            assert hashlib.sha256(path.read_bytes()).hexdigest()==pins[name]["sha256"]
        env=full_job.environment(root,paths,{})
        if sys.platform=="win32":
            shell=Path(os.environ["SYSTEMROOT"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
            assert shutil.which("powershell.exe",path=env["PATH"])==str(shell)
        def run(*args):
            return subprocess.check_output([paths["node"],env["TITAN_PM"],*args],env=env,
                                           cwd=root,text=True,timeout=30).strip()
        assert run("config","get","offline")=="true"
        assert run("config","get","ignore-scripts")=="true"
        assert Path(run("config","get","cache-dir")).resolve()==root/"deps/metadata"
        store=Path(run("store","path")).resolve()
        assert store.is_relative_to(root/"deps/pnpm")
        print("offline pnpm store passed",flush=True)


def check_node_test():
    job=dict(nodeTest=True,steps=[["tools/one.test.mjs"]],tools={"node":"24.21.0"})
    assert full_job.node_test(job)
    for steps in ([["--eval"]],[["one.test.js","--watch"]],[["one.test.js"],["two.test.js"]],[["*.test.mjs"]]):
        assert not full_job.node_test(dict(job,steps=steps))
    assert not full_job.node_test(dict(job,tools={"node":"18.0.0"}))


def check_binary_bytes():
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"cargo"
        data=b"x"*(1024*1024)+b"tail"
        pin=hashlib.sha256(data).hexdigest()
        path.write_bytes(data)
        assert build_tools.matches(path,pin,"cargo")
        with patch.object(hashlib,"sha256",side_effect=AssertionError):
            assert build_tools.matches(path,pin,"cargo")
            for changed in (data[:-1],data+b"1",data[:-1]+b"X",b""):
                path.write_bytes(changed)
                assert not build_tools.matches(path,pin,"cargo")
        assert not build_tools.matches(path,"a"*64,"cargo")
        build_tools.verified.clear()


def check_node_probe():
    with tempfile.TemporaryDirectory() as tmp:
        node=Path(tmp)/"node"
        node.write_bytes(b"first")
        pin=dict(path=str(node),sha256=hashlib.sha256(node.read_bytes()).hexdigest())
        needs={"node":"24.21.0"}
        policy=dict(owners={"project":needs},pins={"node":pin})
        packet=dict(op="work.build-preflight",key="first",tools=needs)
        def inspect():
            return build_tools.inspect(policy,"project",packet)[0]
        failed=subprocess.CompletedProcess([],1,b"")
        success=subprocess.CompletedProcess([],0,b"v24.21.0")
        with patch.object(build_tools,"probe",side_effect=[failed,success,success,success]) as probe, patch.object(build_tools.time,"monotonic",return_value=90) as clock:
            assert inspect()["state"]=="blocked"
            assert inspect()["state"]=="ready" and inspect()["state"]=="ready" and probe.call_count==2
            node.write_bytes(b"other")
            assert inspect()["tools"][0]["status"]=="unverified"
            pin["sha256"]=hashlib.sha256(node.read_bytes()).hexdigest()
            assert inspect()["state"]=="ready" and probe.call_count==3
            clock.return_value=130
            assert inspect()["state"]=="ready" and probe.call_count==4
            assert build_tools.inspect(policy,"outsider",packet)[0]["error"]=="denied"


def exercise(pins,tools):
    check_node_test()
    check_binary_bytes()
    check_node_probe()
    check_store(pins)
    check_seed()
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        cfg=root/"policy"
        def artifact(name,files):
            path=root/name
            with zipfile.ZipFile(path,"w") as z:
                for k,v in files.items():
                    z.writestr(k,v)
            return dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        src=artifact("src",{"verify.mjs":"""import fs from 'node:fs';
if (process.env.TITAN_SECRET || fs.readFileSync(process.env.CARGO_HOME+'/seed','utf8')!=='ok') process.exit(1);
fs.writeFileSync(process.env.CARGO_HOME+'/seed','changed');""","lock":"pin"})
        seed=artifact("deps",{"cargo/seed":"ok"})
        job=dict(source=src,tools=tools,steps=[["verify.mjs"]],cache=seed,
                 locks={"lock":hashlib.sha256(b"pin").hexdigest()})
        host=dict(actors={"a":"one","b":"two"},jobs={"one":{"verify":job}},jobCache=str(root/"cache"),
                  slots=1,cpu=1,ram=512,disk=512,profiles=dict(p=dict(mode="batch",floor=512,disk=512,cpu=1)),
                  controller=dict(db=str(root/"db"),workers=dict(w=dict(profile="p",capabilities=[],pins=pins))),
                  buildTools=dict(owners={"one":tools}))
        def call(key="test",actor="a",op="job",**extra):
            cfg.write_text(json.dumps(host))
            return controller.request(None,cfg,actor,dict(op="work."+op,key=key,recipe="verify",**extra))
        assert call(actor="b")["error"]=="denied"
        assert call(command="whoami")["reason"]=="recipe_only"
        assert call(op="job-preflight")["state"]=="ready"
        assert not (root/"cache").exists()
        for k,kind in (("a","cold"),("b","hit")):
            r=call(k)
            assert r["state"]=="completed" and r["output"]["cache"]==kind,r
            assert call(k)["duplicate"]
        next((root/"cache").iterdir()).write_bytes(b"bad")
        assert call()["reason"]=="cache_integrity"
        job["source"]=artifact("escape",{"../escape":"bad"})
        assert call()["reason"]=="source_archive"
        job["source"]=src
        job["locks"]["lock"]="0"*64
        assert call()["reason"]=="lock_mismatch"
        job["tools"]=dict(tools,pnpm="1.2.3")
        assert call()["diagnostics"]["w"][-1]["status"]=="incompatible"
        job["tools"]=tools
        host["controller"]["workers"]["w"]["pins"]=dict(pins,pnpm=dict(pins["pnpm"],sha256="0"*64))
        assert call()["reason"]=="unverified"
        print("full-job contract passed",flush=True)
