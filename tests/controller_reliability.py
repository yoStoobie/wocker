from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import controller as c
import desktop_worker as worker
import reliability as r


def job(key,capability):
    return c.request("unused",cfg,"primary",dict(op="work.submit",key=key,digest=build,requires=[capability]))


def lease(key):
    with c.ledger(host) as db:
        return db.execute("SELECT * FROM jobs WHERE key=?",(key,)).fetchone()


with tempfile.TemporaryDirectory() as folder:
    root=Path(folder)
    cfg=root/"policy.json"
    build="a"*64
    host=json.loads(Path("examples/local.json").read_text())
    workers={name:dict(profile="local",capabilities=[name]) for name in ("alpha","beta")}
    host.update(controller=dict(db=str(root/"queue"),workers=workers),db=str(root/"broker"),root=str(root/"runs"))
    host["allowed"]["project1/bot1"]=[build]
    cfg.write_text(json.dumps(host))
    job("lost","alpha")
    lost=c.claim(host)
    job("first","alpha")
    job("second","beta")
    job("third","beta")
    assert c.claim(host)["key"]=="second"
    assert c.claim(host) is None
    with c.ledger(host) as db:
        db.execute("UPDATE jobs SET state='uncertain',reason='interrupted' WHERE state='admitting'")
    c.reconcile(host)
    assert lease("lost")["state"]=="uncertain"
    with closing(sqlite3.connect(host["db"])) as db, db:
        db.executescript(Path("migrations/desktop/0001.sql").read_text())
        record=dict(state="released",controller="wrong",owner=lost["owner"],key=lost["lease"],
                    node=host["node"],volume="",name="titan-"+"1"*24,ticket=1,seq=0,allocated=False)
        db.execute("INSERT INTO desktops VALUES(?,?,1,'released',?)",(lost["owner"],lost["lease"],json.dumps(record)))
        db.execute("INSERT INTO transitions(ticket,at,operation,state,elapsed) VALUES(1,0,'cancel','released',0)")
    c.reconcile(host)
    assert lease("lost")["state"]=="uncertain"
    record.update(controller="primary")
    with closing(sqlite3.connect(host["db"])) as db, db:
        db.execute("UPDATE desktops SET record=?",(json.dumps(record),))
    path=root/"runs"/record["name"]
    path.mkdir(parents=True)
    c.reconcile(host)
    assert lease("lost")["state"]=="uncertain"
    path.rmdir()
    c.reconcile(host)
    assert lease("lost")["state"]=="failed"
    assert job("lost","alpha")["id"]==lost["id"]
    assert c.claim(host)["key"]=="first"
    assert lease("second")["state"]=="uncertain"
    print("PASS restart isolation, oldest eligible, missing evidence, ownership, live workspace, safe reclaim")

    with patch("time.monotonic") as clock:
        clock.return_value=0
        limit=r.Deadline(10,25)
        assert limit.observe("waiting")
        clock.return_value=8
        assert limit.observe("progress")
        clock.return_value=16
        assert limit.observe("running")
        clock.return_value=24
        assert limit.observe("cleanup")
        clock.return_value=25
        assert not limit.observe("finished")
        limit=r.Deadline(10,25)
        assert limit.observe("queued")
        clock.return_value=34
        assert limit.observe("queued")
        clock.return_value=35
        assert not limit.observe("running")
    print("PASS progress extension, blocked polling, late reply and hard deadline")

    for state in ("admitting","running"):
        with patch.object(worker,"submit",side_effect=[dict(state=state),subprocess.TimeoutExpired("status",1),{}]) as send:
            assert worker.route([],"job","alpha",build)==1
            ops=[call.args[2] for call in send.call_args_list]
            assert ops==["work.submit","work.status"]+(["work.cancel"] if state=="admitting" else [])
    print("PASS status timeout cancels only waiting work")
