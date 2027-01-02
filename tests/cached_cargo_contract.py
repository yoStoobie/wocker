import copy
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
import zipfile

sys.path.insert(0,str(Path("scripts").resolve()))
import cached_cargo
import controller

host=json.loads(Path(sys.argv[1] if len(sys.argv)>1 else "examples/local.json").read_text())
owner=host["actors"]["primary"]
calls=[]
with tempfile.TemporaryDirectory() as d, ExitStack() as stack:
    root=Path(d)
    config=root/"policy"
    if len(sys.argv)==1:
        tools=dict(cargo="1.90.0",rustc="1.90.0",sccache="0.23.0",node="24.0.0",pnpm="11.0.0")
        pins={}
        for name in tools:
            path=root/name
            if name=="pnpm":
                with zipfile.ZipFile(path,"w") as archive:
                    archive.writestr("bin/pnpm.mjs","fixture")
            else:
                path.write_bytes(name.encode())
            pins[name]=dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        host["buildTools"]=dict(owners={owner:tools})
        host["controller"]=dict(workers=dict(local=dict(profile="local",capabilities=[],pins=pins)))

        def probe(command,cwd):
            name="pnpm" if len(command)==3 else command[0].name
            prefix={"node":"v","pnpm":""}.get(name,name+" ")
            return subprocess.CompletedProcess(command,0,(prefix+tools[name]).encode())

        stack.enter_context(patch.object(controller.build_tools,"probe",side_effect=probe))
        report,paths=controller.routing.select(host,owner,dict(tools=tools),set())
        assert report["state"]=="ready" and paths.keys()==tools.keys()
        tools={k:tools[k] for k in ("cargo","rustc","sccache")}
        host["buildTools"]["owners"][owner]=tools
        plan=dict(tools=tools)
        assert controller.routing.select(host,owner,plan,set())[0]["state"]=="ready"
        path=root/"sccache"
        path.write_bytes(b"changed")
        assert controller.routing.select(host,owner,plan,set())[0]["reason"]=="unverified"
        path.write_bytes(b"sccache")
        assert controller.routing.select(host,owner,dict(tools=dict(tools,rustc="1.89.0")),set())[0]["reason"]=="incompatible"
    tools=host["buildTools"]["owners"][owner]
    host["controller"]["db"]=str(root/"claims")
    worker=next(iter(host["controller"]["workers"].values()))
    pin=worker["pins"]["sccache"]
    approved=pin["sha256"]
    def submit(key,run):
        config.write_text(json.dumps(host))
        packet=dict(op="work.build-preflight",key=key,tools=tools)
        return controller.build_job(config,"primary",packet,run)

    def reject(paths):
        raise AssertionError("Unexpected launch")

    pin["sha256"]="0"*64
    assert submit("bad",reject)["reason"]=="unverified"
    pin["sha256"]=approved
    unapproved=copy.copy(tools)
    del unapproved["sccache"]
    host["buildTools"]["owners"][owner]=unapproved
    assert submit("denied",reject)["error"]=="invalid"
    host["buildTools"]["owners"][owner]=tools

    def admitted(paths):
        assert paths["sccache"]==Path(pin["path"])
        assert submit("other",reject)["reason"]=="busy"
        assert cached_cargo.test_library(paths,root,"test",None,False)["error"]=="invalid_cache_port"
        assert cached_cargo.test_library(paths,root,"--help",1234,False)["error"]=="invalid_package"
        calls.append(True)

    assert submit("approved",admitted)["state"]=="ready"
    assert submit("approved",reject)["duplicate"]
    assert calls==[True]
print("PASS approved wrapper, rejected pins, owner opt-in, capacity and duplicate protection")
