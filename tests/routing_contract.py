from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

sys.path.insert(0,str(Path("scripts").resolve()))
import controller as c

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
    report=api("preflight",**args)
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
