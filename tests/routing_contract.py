from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path("scripts").resolve()))
import controller as c
import cargo_worker

with tempfile.TemporaryDirectory() as tmp:
    tree=Path(tmp)
    source=tree/"Cargo.lock"
    source.write_bytes(b"first")
    before=cargo_worker.snapshot(tree)
    source.write_bytes(b"other")
    assert cargo_worker.snapshot(tree)!=before
    alias=tree/"alias"
    alias.hardlink_to(source)
    with patch.object(cargo_worker,"digest",wraps=cargo_worker.digest) as hashes:
        linked=cargo_worker.snapshot(tree)
        assert hashes.call_count==1 and linked["alias"]==linked["Cargo.lock"]
    alias.unlink()
    alias.write_bytes(b"third")
    assert cargo_worker.snapshot(tree)!=linked
    alias.unlink()
    source.unlink()
    assert not cargo_worker.snapshot(tree)

with tempfile.TemporaryDirectory() as d:
    target=Path(d)
    large=target/"binary"
    large.write_bytes(b"x"*1100000)
    baseline=cargo_worker.snapshot(target,target=True)
    assert cargo_worker.snapshot(target,target=True,previous=baseline)==baseline
    large.write_bytes(b"x"*1099999+b"y")
    try:
        cargo_worker.snapshot(target,target=True,previous=baseline)
    except ValueError as error:
        assert str(error)=="artifact changed"
    else:
        raise AssertionError("changed target accepted")


with tempfile.TemporaryDirectory() as d:
    path=Path(d)/"rustc"
    path.write_bytes(b"tool")
    tools={"cargo":"1.99.0","rustc":"1.99.0"}
    packet=dict(op="work.build-preflight",key="x",tools=tools)
    policy=dict(owners={"owner":tools},pins={"rustc":dict(path=str(path),sha256=hashlib.sha256(b"tool").hexdigest())})
    with patch.object(c.build_tools,"probe") as probe:
        report,_=c.build_tools.inspect(policy,"owner",packet,fail_fast=True)
        assert report["state"]=="blocked" and report["tools"][0]["status"]=="missing"
        probe.assert_not_called()


binary,fixture,inputs=map(Path,sys.argv[1:])
host=json.loads(inputs.read_text())
needs=host["buildTools"]["owners"]["project1/bot1"]
pins=host["buildTools"]["pins"]
with tempfile.TemporaryDirectory() as tmp:
    base=Path(tmp)
    cfg=base/"policy"
    store=base/"approved"
    store.mkdir()
    digest=hashlib.sha256(fixture.read_bytes()).hexdigest()
    shutil.copyfile(fixture,store/digest)
    worker=dict(profile="local",capabilities=["cpu"],pins=pins)
    bad=dict(worker,pins={"rustc":pins["rustc"]})
    workers=dict(first=bad,second=worker)
    host.update(db=str(base/"broker"),runtime=str(Path("scripts/local.py").resolve()),
                root=str(base/"runs"),store=str(store),controller=dict(db=str(base/"queue"),workers=workers))
    host["allowed"]["project1/bot1"]=[digest]
    def save():
        cfg.write_text(json.dumps(host))
    def api(op,key="one",**opts):
        return c.request(binary,cfg,"primary",dict(op="work."+op,key=key,**opts))
    args=dict(digest=digest,tools=needs,requires=["cpu"],memoryMiB=128,diskMiB=32)
    host["profiles"]["local"].update(floor=128,ram=192)
    save()
    with closing(sqlite3.connect(base/"queue")) as db:
        db.executescript(Path("migrations/controller/0001.sql").read_text())
        db.execute("INSERT INTO jobs(owner,actor,key,lease,digest,needs,state,created) VALUES(?,?,?,?,?,?,?,?)",
                   ("project1/bot1","primary","old","prior",digest,"[]","cancelled",1))
        db.commit()
    assert api("status","old")["state"]=="cancelled"
    with c.ledger(host) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0]==2
    calls=[]
    packet=dict(op="work.build-preflight",key="build",tools=needs,requires=["cpu"])
    def build(paths):
        calls.append(sorted(paths))
    built=c.build_job(cfg,"primary",packet,build)
    assert built["worker"]=="second" and built["workers"]["first"]=="missing",built
    assert c.build_job(cfg,"primary",packet,build)["duplicate"]
    assert len(calls)==1
    with patch.object(c.build_tools,"epoch",return_value=1) as clock, patch.object(c.build_tools,"probe",wraps=c.build_tools.probe) as probes:
        report=api("preflight",**args)
        count=probes.call_count
        assert count==3,count
        assert api("preflight",**args)==report and probes.call_count==count
        assert api("preflight",**dict(args,tools=dict(needs,cargo="0.0.1")))["workers"]["second"]=="incompatible"
        saved=pins["cargo"]
        pins["cargo"]=dict(saved,sha256="0"*64)
        save()
        assert api("preflight",**args)["workers"]["second"]=="unverified"
        pins["cargo"]=saved
        save()
        clock.return_value=2
        assert api("preflight",**args)==report and probes.call_count==2*count
        assert c.request(binary,cfg,"primary",packet)["state"]=="ready"
        assert probes.call_count>2*count
    assert report["worker"]=="second" and report["workers"]["first"]=="missing",report
    assert api("preflight",**dict(args,diskMiB=999))["reason"]=="resources"
    assert api("submit",**dict(args,tools=dict(needs,**{"cargo-deny":"0.18.0"})))["reason"]=="missing"
    worker["busy"]=True
    save()
    with c.ledger(host) as db:
        assert c.reliability.health(host,db,c.now())["workers"]["second"]["state"]=="busy"
    assert api("preflight",**args)["reason"]=="busy"
    assert api("submit",**args)["state"]=="queued"
    assert api("submit","next",**args)["state"]=="queued"
    c.pump(binary,cfg,"--drain")
    assert api("status")["reason"]=="busy" and api("status","next")["state"]=="queued"
    assert api("cancel","next")["state"]=="cancelled"
    assert not (base/"broker").exists()
    worker["busy"]=False
    save()
    c.pump(binary,cfg,"--drain")
    result=api("result")
    assert result["worker"]=="second" and result["reply"]["result"]=="1",result
    assert api("submit",**args)["state"]=="succeeded"
    assert api("submit",**dict(args,memoryMiB=127))["error"]=="conflict"
    assert api("submit","changed",**args)["state"]=="queued"
    worker["validUntilMs"]=1
    save()
    c.pump(binary,cfg,"--drain")
    assert api("status","changed")["reason"]=="stale"
    with c.ledger(host) as db:
        assert c.reliability.health(host,db,c.now())["workers"]["second"]["state"]=="stale"
    del worker["validUntilMs"]
    save()
    assert api("submit","revoked",**args)["state"]=="queued"
    worker["pins"]={}
    save()
    c.pump(binary,cfg,"--drain")
    assert api("status","revoked")["reason"]=="missing"
    worker["pins"]=pins
    save()
    packet["key"]="interrupted"
    def interrupt(paths):
        raise TimeoutError()
    try:
        c.build_job(cfg,"primary",packet,interrupt)
    except TimeoutError:
        pass
    held=c.build_job(cfg,"primary",packet,build)
    assert held["state"]=="uncertain" and held["duplicate"] and len(calls)==1
    with c.ledger(host) as db:
        view=c.reliability.health(host,db,c.now())["workers"]["second"]
        assert view["phase"]=="build" and view["state"]=="uncertain",view
    assert api("submit","lost",**args)["state"]=="queued"
    with c.ledger(host) as db:
        db.execute("UPDATE jobs SET state='admitting',worker='second' WHERE key='lost'")
    c.pump(binary,cfg,"--drain")
    assert api("submit","lost",**args)["state"]=="uncertain"
    assert api("preflight",**args)["reason"]=="busy"
    with closing(sqlite3.connect(base/"broker")) as db:
        assert db.execute("select state from desktops").fetchall()==[("released",)]
        assert db.execute("select count(*) from transitions where operation='run' and state='ready'").fetchone()==(1,)
    assert not list((base/"runs").iterdir())
    print("ROUTED",json.dumps(dict(worker=result["worker"],workers=report["workers"],metrics=result["metrics"],starts=1,clean=True)))
print("PASS routing, busy FIFO, resource limits, missing plugin, stale, revoked, duplicate, uncertain, cleanup")
