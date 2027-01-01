from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

binary,fixture=map(Path,sys.argv[1:3])
with tempfile.TemporaryDirectory() as tmp:
    base=Path(tmp)
    digest=hashlib.sha256(fixture.read_bytes()).hexdigest()
    store=base/"store"
    store.mkdir()
    (store/digest).write_bytes(fixture.read_bytes())
    cfg=base/"local.json"
    host=json.loads(Path("examples/local.json").read_text())
    host.update(db=str(base/"broker"),runtime=str(Path("scripts/local.py").resolve()),
                store=str(store),root=str(base/"runs"),queue=3,ttl=120)
    host["allowed"]["project1/bot1"]=[digest]
    host["profiles"]["local"].update(floor=128,ram=192)
    cfg.write_text(json.dumps(host))
    command=[sys.executable,"-I","scripts/service.py",binary,cfg]
    drain=[sys.executable,"-I","scripts/controller.py",binary,cfg,"--drain"]

    def api(op,key,actor="primary",**fields):
        request=dict(op=op[4:] if op.startswith("raw.") else "work."+op,key=key,**fields)
        if actor=="--home":
            request=dict(version=1,actor="primary",project="project1",principal="bot1",request=request)
        p=subprocess.run([*command,actor],input=json.dumps(request)+"\n",text=True,capture_output=True,timeout=10,check=True)
        return json.loads(p.stdout)

    def submit(key):
        return api("submit",key,digest=digest,requires=["cpu"])

    assert submit("one")=={"error":"disabled"}
    host["controller"]=dict(db=str(base/"queue"),workers={"local1":{"profile":"local","capabilities":["cpu"]}})
    cfg.write_text(json.dumps(host))
    assert api("submit","none",digest=digest,requires=["gpu"])=={"error":"unsupported"}
    assert api("submit","none",digest="0"*64)["error"]=="denied"
    with ThreadPoolExecutor(4) as pool:
        first=list(pool.map(submit,["one"]*4))
    assert len({r["id"] for r in first})==1
    assert api("submit","one",digest=digest,requires=[])["error"]=="conflict"
    assert api("status","one","second")["error"]=="missing"
    assert api("status","one","--home")["state"]=="queued"
    assert submit("two")["state"]==submit("three")["state"]=="queued"
    assert submit("four")["error"]=="backpressure"
    assert api("cancel","two")["state"]=="cancelled"
    assert submit("four")["state"]=="queued"
    subprocess.run(drain,timeout=60,check=True)
    for key in ("one","three","four"):
        response=api("result",key)
        assert response["state"]=="succeeded" and response["reply"]["result"]=="1",response
        assert response["worker"]=="local1"
        if sys.platform=="linux":
            assert response["metrics"]["peakRssKiB"]>0 and response["metrics"]["cpuMs"]>=0
        print(key,response["metrics"])
    with closing(sqlite3.connect(base/"queue")) as db:
        assert db.execute("SELECT key FROM jobs WHERE state='succeeded' ORDER BY id").fetchall()==[("one",),("three",),("four",)]
        assert all("result" not in m and digest not in m for m, in db.execute("SELECT metrics FROM jobs"))
    assert submit("one")["state"]=="succeeded"
    assert api("result","one","second")["error"]=="missing"
    assert api("cancel","one")["error"]=="too_late"
    assert submit("revoked")["state"]=="queued"
    host["expires"]={"primary":1}
    cfg.write_text(json.dumps(host))
    assert api("result","one")["error"]=="denied"
    subprocess.run(drain,timeout=10,check=True)
    host.pop("expires")
    cfg.write_text(json.dumps(host))
    assert api("status","revoked")["reason"]=="revoked"
    host["slots"]=1
    cfg.write_text(json.dumps(host))
    assert api("raw.acquire","occupied",profile="local")["state"]=="ready"
    assert submit("admission")["state"]=="queued"
    pump=subprocess.Popen(drain)
    limit=time.monotonic()+10
    while api("status","admission")["state"]!="admitting":
        assert time.monotonic()<limit
        time.sleep(.05)
    assert api("cancel","admission")["state"]=="cancelling"
    assert pump.wait(timeout=10)==0
    assert api("status","admission")["state"]=="cancelled"
    assert api("raw.cancel","occupied")["state"]=="released"
    if len(sys.argv)>3:
        bad=Path(sys.argv[3]).read_bytes()
        other=hashlib.sha256(bad).hexdigest()
        (store/other).write_bytes(bad)
        pair=[digest,other]
        host["checks"]={"native":digest,"broken":other}
        cfg.write_text(json.dumps(host))
        assert api("preflight","inspect",digest=digest,checks=["missing"])["error"]=="missing_dependency"
        assert api("preflight","inspect",digest=digest,checks=["broken"])["error"]=="denied"
        assert api("preflight","inspect",digest=digest,checks=["native"])["state"]=="unverified"
        assert api("submit","pre",digest=digest,checks=["native"])["state"]=="queued"
        assert api("submit","batch",digests=pair)["error"]=="denied"
        host["allowed"]["project1/bot1"].append(other)
        cfg.write_text(json.dumps(host))
        assert api("submit","blocked",digests=pair,checks=["broken"])["state"]=="queued"
        subprocess.run(drain,timeout=60,check=True)
        blocked=api("status","blocked")
        assert blocked["state"]=="failed" and blocked["reason"]=="dependency_failed" and blocked["metrics"]["completed"]==0,blocked
        assert api("result","pre")["reply"]["result"]=="1"
        assert not list((base/"runs").iterdir())
        for invalid in ([],[digest],[digest]*9,digest):
            assert api("submit","batch",digests=invalid)["error"]=="invalid"
        assert api("submit","batch",digests=pair,digest=digest)["error"]=="invalid"
        with ThreadPoolExecutor(2) as pool:
            rows=list(pool.map(lambda _: api("submit","batch",digests=pair),range(2)))
        assert rows[0]["id"]==rows[1]["id"]
        assert api("submit","batch",digests=pair[::-1])["error"]=="conflict"
        assert api("submit","stop",digests=pair[::-1])["state"]=="queued"
        subprocess.run(drain,timeout=60,check=True)
        for name,expected in (("batch",[0,19]),("stop",[19])):
            response=api("result",name)
            assert response["reason"]=="exit" and [r["exit"] for r in response["replies"]]==expected,response
            assert api("result",name,"second")["error"]=="missing"
            assert api("result",name,"operator")["error"]=="missing"
        host["allowed"]["project1/bot1"].remove(other)
        cfg.write_text(json.dumps(host))
        assert api("result","batch")["error"]=="denied"
        assert not list((base/"runs").iterdir())
        print("PASS batch conflict, authorization, per-case exits, fail-fast cleanup")
    assert submit("lost")["state"]=="queued"
    with closing(sqlite3.connect(base/"queue")) as db, db:
        db.execute("UPDATE jobs SET state='running' WHERE key='lost'")
    subprocess.run(drain,timeout=10,check=True)
    assert submit("lost")["state"]=="uncertain"
    assert api("result","lost")["error"]=="unconfirmed"
    with closing(sqlite3.connect(base/"broker")) as db:
        assert db.execute("SELECT count(*) FROM transitions WHERE operation='run' AND state='ready'").fetchone()==((9 if len(sys.argv)>3 else 3),)
    assert not list((base/"runs").iterdir())
    print("PASS opt-in, scope, Home, race, FIFO, pressure, result, cancellation, interrupted dispatch")
