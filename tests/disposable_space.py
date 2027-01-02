import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile


def call(op,key="first",actor="a",deny=False,**args):
    result=subprocess.run([binary,config,actor],input=json.dumps(dict(op=op,key=key,**args)),
                          capture_output=True,text=True,timeout=45)
    body=json.loads(result.stdout)
    assert bool(result.returncode)==deny,(op,body)
    return body


binary,probe=map(Path,sys.argv[1:])
with tempfile.TemporaryDirectory() as temp:
    base=Path(temp)
    config=base/"policy"
    root=base/"leases"
    digest=hashlib.sha256(probe.read_bytes()).hexdigest()
    (base/digest).write_bytes(probe.read_bytes())
    fixed=dict(os="linux",isolation="landlock",digest=digest)
    profile=dict(mode="batch",cpu=1,ram=192,floor=128,disk=16,fixed=fixed)
    host=dict(db=str(base/"db"),node="local",runtime=str(Path("scripts/local.py").resolve()),
              store=temp,root=str(root),slots=1,cpu=1,ram=192,disk=32,owner_disk=32,
              grace=5,ttl=60,queue=8,actors={"a":"p/a","other":"p/a","foreign":"p/b"},
              allowed={"p/a":[digest,"f"*64]},profiles={"fixed":profile,
              "vm":dict(profile,fixed=dict(fixed,isolation="machine"))})
    config.write_text(json.dumps(host))
    call("acquire",profile="vm",deny=True)
    call("acquire",profile="fixed",volume="persistent",deny=True)
    assert not root.exists()
    first=call("acquire",profile="fixed")["receipt"]
    handle=dict(space=first["space"],generation=first["generation"])
    assert first==dict(handle,os="linux",image=digest,teardown="pending")
    call("acquire","second",profile="fixed",deny=True,**handle)
    call("run",actor="other",sequence=1,digest=digest,deny=True,**handle)
    call("run",actor="foreign",sequence=1,digest=digest,deny=True,**handle)
    call("run",sequence=1,digest="f"*64,deny=True,**handle)
    call("run",sequence=1,digest=digest,deny=True)
    call("run",sequence=1,digest=digest,target="inventory",deny=True,**handle)
    assert call("run",sequence=1,digest=digest,**handle)["reply"]["result"]=="1"
    call("export",**handle)
    assert call("release",**handle)["receipt"]["teardown"]=="confirmed"
    assert not list(root.iterdir())
    second=call("acquire","second",profile="fixed",**handle)["receipt"]
    assert second["space"]==first["space"] and second["generation"]>first["generation"]
    current=dict(space=second["space"],generation=second["generation"])
    call("run","second",sequence=1,digest=digest,deny=True,**handle)
    call("export",deny=True,**handle)
    call("acquire","third",profile="fixed",deny=True,**handle)
    folder,=root.iterdir()
    obstruction=folder/"unexpected"
    obstruction.touch()
    assert call("cancel","second",deny=True,**current)["error"]=="quarantine"
    assert call("status","second",**current)["receipt"]["teardown"]=="held"
    waiting=call("acquire","waiting",profile="fixed")
    assert waiting["state"]=="queued"
    obstruction.unlink()
    assert call("reconcile","second",**current)["receipt"]["teardown"]=="confirmed"
    subprocess.run([sys.executable,"scripts/desktop_sweep.py",binary,config],check=True)
    pending=waiting["receipt"]
    queued=dict(space=pending["space"],generation=pending["generation"])
    assert call("status","waiting",**queued)["state"]=="ready"
    with sqlite3.connect(host["db"]) as db:
        db.execute("UPDATE desktops SET record=json_set(record,'$.expires',0) WHERE key='waiting'")
    subprocess.run([sys.executable,"scripts/desktop_sweep.py",binary,config],check=True)
    assert call("status","waiting",**queued)["receipt"]["teardown"]=="confirmed"
    with subprocess.Popen([binary,config,"a","--stream"],stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,text=True) as broker:
        def send(op,**fields):
            print(json.dumps(dict(op=op,key="streamed",**fields)),file=broker.stdin,flush=True)
            return json.loads(broker.stdout.readline())
        opened=send("acquire",profile="fixed")
        receipt=opened["receipt"]
        fresh=dict(space=receipt["space"],generation=receipt["generation"])
        assert send("run",sequence=opened["sequence"],digest=digest,**fresh)["reply"]["result"]=="1"
        assert send("cancel",**fresh)["receipt"]["teardown"]=="confirmed"
        broker.stdin.close()
        assert broker.wait(timeout=10)==0
    assert not list(root.iterdir())
    print("PASS fixed image, controller fencing, replacement, reconciliation and expiry")
