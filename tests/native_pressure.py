from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

binary=sys.argv[1]
stats={}


def call(op,i,**args):
    start=time.perf_counter()
    process=subprocess.run([binary,config,str(i%3)],text=True,capture_output=True,timeout=45,
                           input=json.dumps(dict(op=op,key=str(i),**args)))
    if process.returncode:
        raise RuntimeError(i,op,process.stdout)
    result=json.loads(process.stdout)
    stats.setdefault(op,[]).append(time.perf_counter()-start)
    return result


def execute(i):
    data=call("run",i,digest=digests[demand[i]],sequence=1)
    assert data["reply"]["exit"]==0 and data["reply"]["result"]=="1",data
    assert call("export",i)["reply"]["result"]=="1"


def admit(i):
    result=call("poll",i)
    assert result["state"]=="ready",result
    stats.setdefault("wait",[]).append(result["queueMs"]/1000)


with tempfile.TemporaryDirectory() as temp:
    base=Path(temp)
    root=base/"root"
    (root/"sibling").mkdir(parents=True)
    (root/"sibling"/"private").write_text("protected")
    digests=[]
    for exe in sys.argv[2:4]:
        digest=hashlib.sha256(Path(exe).read_bytes()).hexdigest()
        shutil.copyfile(exe,base/digest)
        digests.append(digest)
    config=base/"host.json"
    owners={str(i):"project/bot"+str(i) for i in range(3)}
    config.write_text(json.dumps(dict(db=str(base/"db"),root=str(root),store=str(base),
        node="load",runtime=str(Path("scripts/local.py").resolve()),actors=owners,
        allowed={owner:digests for owner in owners.values()},cpu=2,ram=256,slots=2,disk=64,
        owner_disk=32,ttl=600,grace=10,queue=32,
        profiles={"batch":dict(mode="batch",cpu=1,ram=128,floor=128,disk=16)})))
    demand=[0,1]*3+[1]*6+[0]*6+[1,0]*3
    with ThreadPoolExecutor(2) as pool:
        for i in range(len(demand)):
            status=call("acquire",i,profile="batch")
            assert status["state"]==("ready" if i<2 else "queued"),status
        assert call("poll",len(demand)-1)["state"]=="queued"
        for i in range(0,len(demand),2):
            ids=[i,i+1]
            list(pool.map(execute,ids))
            start=time.perf_counter()
            assert all(x["state"]=="released" for x in pool.map(lambda k:call("release",k),ids))
            if i+2<len(demand):
                admit(i+2)
                admit(i+3)
                stats.setdefault("pairHandoff",[]).append(time.perf_counter()-start)
    assert not list(root.glob("titan-*"))
    print("native CPU-only: 24 runs, 22 queued, 2 concurrent, 0 failures, 0 retained")
    for key,values in stats.items():
        values.sort()
        print(key,len(values),"ms nearest rank p50/p95/p99/max",
              *[round(values[math.ceil(p*len(values))-1]*1000,1) for p in (.5,.95,.99,1)])
