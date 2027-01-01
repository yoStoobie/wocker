import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

binary, probe, heavy = map(Path,sys.argv[1:4])
os.environ["TITAN_CANARY"]="private"
timing = {}


def request(op,key,deny=False,**extra):
    start=time.monotonic()
    result=subprocess.run([binary,config,key],input=json.dumps(dict(op=op,key=extra.pop("run",key),**extra)),
                          text=True,capture_output=True,timeout=45)
    duration=time.monotonic()-start
    if bool(result.returncode)!=deny:
        raise RuntimeError(op,key,result.stdout,result.stderr)
    data=json.loads(result.stdout)
    if not deny:
        timing.setdefault(op,[]).append(duration)
    return data


def launch(key):
    return request("acquire",key,profile="local",volume="work" if key=="a" else "")


def execute(key):
    response=request("run",key,digest=digest,sequence=1)
    assert response["reply"]["exit"]==0, response
    assert response["reply"]["result"]=="1",response


with tempfile.TemporaryDirectory() as folder:
    base=Path(folder)
    config=base/"host.json"
    digest=hashlib.sha256(probe.read_bytes()).hexdigest()
    builds=base/"builds"
    builds.mkdir()
    shutil.copyfile(probe,builds/digest)
    large=hashlib.sha256(heavy.read_bytes()).hexdigest()
    shutil.copyfile(heavy,builds/large)
    root=base/"sandboxes"
    sibling=root/"sibling"
    sibling.mkdir(parents=True)
    (sibling/"private").write_text("sibling")
    profile=dict(cpu=1,ram=192,floor=128,disk=16,mode="batch")
    config.write_text(json.dumps(dict(db=str(base/"db"),root=str(root),store=str(builds),
        runtime=str(Path("scripts/local.py").resolve()),node="local",slots=2,cpu=2,ram=320,disk=96,
        owner_disk=48,grace=5,ttl=180,queue=32,actors={**{key:"project/"+key for key in "abc"},"human":"project/a","expired":"project/a"},
        expires={"expired":1},allowed={"project/a":[digest,large],"project/b":[digest,large],"project/c":[digest]},
        profiles={"local":profile,"gpu":dict(profile,gpu=True),"gui":dict(profile,mode="desktop")})))
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        assert all(v["state"]=="ready" for v in pool.map(launch,["a","b"]))
        assert launch("c")["state"]=="queued"
        request("status","b",run="a",deny=True)
        request("status","expired",run="a",deny=True)
        request("status","revoked",run="a",deny=True)
        request("handoff","a",target="b",deny=True)
        request("run","human",run="a",sequence=1,digest=digest,deny=True)
        request("run","a",sequence=1,digest="f"*64,deny=True)
        request("swap","a",sequence=1,digest=digest,deny=True)
        list(pool.map(execute,["a","b"]))
        assert not (sibling/"write").exists()
        request("run","b",sequence=1,digest=digest,deny=True)
        request("export","b")
        assert request("release","b")["state"]=="released"
        assert request("poll","c")["state"]=="ready"
        assert request("burst","a")["chargeMiB"]==192
        assert request("reclaim","a")["chargeMiB"]==128
        assert request("release","a")["state"]=="stopped"
        resume=request("acquire","a",profile="local",volume="work",run="new")
        assert request("run","a",run="new",sequence=resume["sequence"],digest=digest)["reply"]["result"]=="2"
        request("release","a",run="new")
        request("cancel","c")
        request("acquire","b",run="gpu",profile="gpu",deny=True)
        request("acquire","b",run="gui",profile="gui",deny=True)
        request("acquire","c",run="revocation",profile="local")
        original=config.read_text()
        revoked=json.loads(original)
        del revoked["actors"]["c"]
        config.write_text(json.dumps(revoked))
        request("run","c",run="revocation",sequence=1,digest=digest,deny=True)
        config.write_text(original)
        request("cancel","c",run="revocation")
        for i,pair in enumerate([(digest,large),(large,large),(digest,digest),(large,digest)]):
            def cycle(k):
                key=f"{k}-{i}"
                opened=request("acquire",k,profile="local",run=key)
                assert opened["state"]=="ready"
                measured=request("run",k,run=key,digest=pair[int(k=="b")],sequence=1)
                assert measured["reply"]["result"]=="1",measured
                request("export",k,run=key)
                assert request("release",k,run=key)["state"]=="released"
            list(pool.map(cycle,["a","b"]))
        request("acquire","a",run="race",profile="local")
        def same_run(_):
            return subprocess.run([binary,config,"a"],input=json.dumps(dict(op="run",key="race",sequence=1,digest=digest)),
                                  capture_output=True,text=True,timeout=45).returncode
        assert sorted(pool.map(same_run,range(2)))==[0,1]
        request("export","a",run="race")
        request("release","a",run="race")
    assert len(list(root.glob("titan-*")))==1
    print("real native restricted batch, two concurrent, CPU only")
    for op,samples in timing.items():
        ordered=sorted(samples)
        print(op,len(samples),"ms p50/p95/max",*[round(ordered[int(p*(len(samples)-1))]*1000,1) for p in (.5,.95,1)])
