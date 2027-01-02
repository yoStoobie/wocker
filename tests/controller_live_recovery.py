from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import controller as c

binary,fixture=sys.argv[1:3]
native=c.broker
if len(sys.argv)==4:
    def interrupt(*args,**kwargs):
        answer=native(*args,**kwargs)
        if args[3]=="release":
            os._exit(42)
        return answer

    c.broker=interrupt
    c.pump(binary,sys.argv[3],"--drain")
    raise AssertionError("release not reached")


with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    cfg=root/"config.json"
    host=json.loads(Path("examples/local.json").read_text())
    digest=hashlib.sha256(Path(fixture).read_bytes()).hexdigest()
    store=root/"store"
    store.mkdir()
    (store/digest).write_bytes(Path(fixture).read_bytes())
    workers={name:dict(profile="local",capabilities=[name]) for name in ("alpha","beta")}
    host.update(controller=dict(db=str(root/"queue"),workers=workers),db=str(root/"broker"),
                runtime=str(Path("scripts/local.py").resolve()),store=str(store),root=str(root/"runs"))
    host["profiles"]["local"].update(floor=128,ram=192)
    host["allowed"]["project1/bot1"]=[digest]
    cfg.write_text(json.dumps(host))

    def request(op,key,**kwargs):
        return c.request(binary,cfg,"primary",dict(op="work."+op,key=key,**kwargs))

    def submit(key,cap):
        return request("submit",key,digest=digest,requires=[cap])

    def expect(key):
        result=request("result",key)
        assert result["state"]=="succeeded" and result["reply"]["result"]=="1",result

    def wait_for(key,state):
        until=time.monotonic()+45
        while request("status",key)["state"]!=state:
            assert time.monotonic()<until,(key,request("status",key))
            time.sleep(.05)

    submit("finished","alpha")
    proc=subprocess.run([sys.executable,"-I",__file__,binary,fixture,cfg],timeout=90)
    assert proc.returncode==42,proc.returncode
    assert request("status","finished")["state"]=="cleanup"
    submit("after","alpha")
    c.pump(binary,cfg,"--drain")
    with c.ledger(host):
        expect("finished")
        expect("after")
        assert request("status","after")["state"]=="succeeded"
    assert submit("finished","alpha")["metrics"]["reconciled"]
    with closing(sqlite3.connect(host["db"])) as db:
        assert db.execute("SELECT count(*) FROM transitions WHERE operation='run' AND state='ready'").fetchone()==(2,)
    print("PASS hard exit after release, restart, retained result, exact run count")

    arrived=threading.Event()
    resume=threading.Event()

    def delayed(*args,**kwargs):
        if args[3]=="acquire" and args[2]["key"]=="late":
            arrived.set()
            assert resume.wait(60)
        return native(*args,**kwargs)

    submit("late","alpha")
    submit("next","alpha")
    with patch.object(c,"broker",delayed),ThreadPoolExecutor(1) as pool:
        pump=pool.submit(c.pump,binary,cfg,"--drain")
        try:
            assert arrived.wait(5)
            submit("independent","beta")
            wait_for("independent","succeeded")
            expect("independent")
            assert request("status","next")["state"]=="queued"
            check=subprocess.check_output([sys.executable,"-I","scripts/controller.py",binary,cfg,"--health"],timeout=15)
            view=json.loads(check)
            assert view["dispatcherLive"] and view["workers"]["alpha"]["state"]=="admitting",view
            assert view["workers"]["beta"]["capacityFits"] and view["workers"]["alpha"]["progressAgeMs"]>0
            assert digest not in str(view) and "project1" not in str(view)
        finally:
            resume.set()
        pump.result(timeout=90)
    expect("late")
    expect("next")
    print("PASS delayed admission, independent worker, FIFO within capability, health and capacity")

    def interrupted(*args,**kwargs):
        if args[3]=="run" and args[2]["key"]=="lost":
            raise subprocess.TimeoutExpired("broker",60)
        return native(*args,**kwargs)

    submit("lost","alpha")
    submit("held","alpha")
    submit("safe","beta")
    with patch.object(c,"broker",interrupted):
        c.pump(binary,cfg,"--drain")
    assert request("status","lost")["state"]=="uncertain"
    assert request("status","held")["state"]=="queued"
    expect("safe")
    with c.ledger(host) as db:
        row=db.execute("SELECT * FROM jobs WHERE key='lost'").fetchone()
        view=c.reliability.health(host,db,c.now())
        assert not view["dispatcherLive"] and view["available"]["slots"]==1,view
    assert native(binary,cfg,row,"cancel")["state"]=="released"
    c.pump(binary,cfg,"--drain")
    assert submit("lost","alpha")["state"]=="failed"
    expect("held")
    assert not list((root/"runs").iterdir())
    print("PASS broker timeout, held charge, sibling completion, verified cleanup and reuse")

    host["slots"]=1
    cfg.write_text(json.dumps(host))
    def raw(name,op):
        return native(binary,cfg,dict(actor="primary",lease=name),op,profile="local")

    assert raw("occupant","acquire")["state"]=="ready"
    assert raw("ahead","acquire")["state"]=="queued"
    submit("waiting","alpha")
    deadline=c.reliability.Deadline
    with patch.object(c.reliability,"Deadline",lambda *_:deadline(6,20)),ThreadPoolExecutor(1) as pool:
        pump=pool.submit(c.pump,binary,cfg,"--drain")
        until=time.monotonic()+15
        while True:
            with c.ledger(host) as db:
                view=c.reliability.health(host,db,c.now())
            worker=view["workers"]["alpha"]
            if worker["phase"]=="waiting" and worker["workerHeartbeatAgeMs"]<worker["progressAgeMs"]:
                break
            assert time.monotonic()<until,view
            time.sleep(.1)
        assert not worker["capacityFits"] and view["available"]["slots"]==0
        previous=request("status","waiting")["metrics"]["progressAt"]
        assert raw("ahead","cancel")["state"]=="released"
        pump.result(timeout=25)
    job=request("status","waiting")
    assert job["state"]=="failed" and job["reason"]=="admission_stalled",job
    assert job["metrics"]["totalMs"]>=8000 and job["metrics"]["progressAt"]>previous
    assert raw("occupant","cancel")["state"]=="released"
    submit("resumed","alpha")
    c.pump(binary,cfg,"--drain")
    expect("resumed")
    assert not list((root/"runs").iterdir())
    print("PASS live capacity pressure, independent heartbeat, queue progress, bounded stall, replacement job")

    output=root/"receipts"
    output.mkdir()
    adapter=Path("scripts/desktop_worker.py").resolve()
    client=subprocess.Popen([sys.executable,"-I",adapter,"--controller",str(Path(binary).resolve()),cfg,
                             "primary","adapter","beta",digest],cwd=output)
    try:
        until=time.monotonic()+20
        while request("status","adapter").get("state")!="queued":
            assert time.monotonic()<until and client.poll() is None
            time.sleep(.05)
        c.pump(binary,cfg,"--drain")
        assert client.wait(timeout=30)==0
    finally:
        if client.poll() is None:
            client.terminate()
            client.wait(timeout=10)
    manifest=json.loads((output/"titan-output.json").read_text())
    data=(output/"qa-output-000000.bin").read_bytes()
    assert hashlib.sha256(data).hexdigest()==manifest["files"][0]["sha256"]
    assert json.loads(data)["reply"]["result"]=="1"
    print("PASS worker adapter, private pipe, native payload and verified output receipt")

    import local
    client=c.Broker()

    def send(op,**fields):
        frame=json.dumps(dict(op=op,key="stream",**fields))+"\n"
        return client.call((binary,cfg,"primary"),frame.encode(),30)

    try:
        lease=send("acquire",profile="local")
        process=client.process
        folder=next(Path(host["root"]).iterdir())
        marker=folder/"leftover"
        marker.touch()
        try:
            local.pristine(folder,folder/"state",None)
            raise AssertionError("dirty workspace accepted")
        except RuntimeError:
            marker.unlink()
        for _ in range(2):
            lease=send("run",sequence=lease["sequence"],digest=digest)
            assert lease["reply"]["result"]=="1"
        send("export")
        assert send("release")["state"]=="released" and not folder.exists()
        assert client.process is process
        cfg.write_text(json.dumps(dict(host,actors={})))
        try:
            send("status")
            raise AssertionError("revoked actor accepted")
        except ValueError:
            assert process.poll() is not None
        cfg.write_text(json.dumps(host))
        assert send("status")["state"]=="released"
        client.process.kill()
        client.process.wait()
        assert send("status")["state"]=="released"
    finally:
        client.close()
    print("PASS broker reuse, clean state, revocation and interrupted pipe recovery")
