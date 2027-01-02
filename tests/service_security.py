import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

with tempfile.TemporaryDirectory() as directory:
    base=Path(directory)
    config=base/"policy.json"
    policy=dict(node="local",root=str(base/"root"),db=str(base/"db"),runtime=str(Path("scripts/local.py").resolve()),
                slots=1,cpu=1,ram=128,disk=32,owner_disk=16,queue=3,ttl=60,grace=1,allowed={},
                actors={"agent":"p/1","peer":"p/2","human":"p/1"},
                profiles={"local":dict(mode="batch",cpu=1,ram=128,floor=128,disk=16)})
    config.write_text(json.dumps(policy))
    command=[sys.executable,"-I","scripts/service.py",sys.argv[1],str(config)]
    def request(caller,**fields):
        response=subprocess.run([*command,caller],text=True,input=json.dumps(fields)+"\n",
                                capture_output=True,check=True,timeout=30)
        return json.loads(response.stdout)
    opened=request("agent",op="acquire",key="one",profile="local")
    assert opened["state"]=="ready",opened
    assert request("peer",op="cancel",key="one")["error"]=="missing"
    assert request("agent",op="status",key="one",actor="peer").get("error")
    assert request("agent",op="handoff",key="one",target="human")["state"]=="ready"
    assert request("agent",op="disconnect",key="one")["error"]=="controller"
    assert request("human",op="disconnect",key="one")["state"]=="grace"
    time.sleep(1.1)
    assert request("human",op="connect",key="one").get("error")
    subprocess.run([sys.executable,"-I","scripts/desktop_sweep.py",sys.argv[1],config],check=True)
    assert request("human",op="status",key="one")["state"]=="released"
    assert request("peer",op="acquire",key="two",profile="local")["state"]=="ready"
    db=sqlite3.connect(policy["db"])
    db.execute("UPDATE desktops SET state='pending',record=json_set(record,'$.state','pending','$.started',1) WHERE key='two'")
    db.commit()
    db.close()
    subprocess.run([sys.executable,"-I","scripts/desktop_sweep.py",sys.argv[1],config],check=True)
    assert request("peer",op="status",key="two")["state"]=="quarantine"
    assert request("agent",op="acquire",key="again",profile="local")["state"]=="queued"
    print("Service principal, expiry, handoff, restart, quarantine and reassignment passed")

    digest="a"*64
    runtime=base/"provider.py"
    runtime.write_text("""import json,sys
from pathlib import Path
job=json.load(sys.stdin)
saved=Path(__file__).with_suffix(".proof")
if job["action"]=="create":
    saved.write_text(json.dumps(job["proof"]))
print(json.dumps(dict(ok=True,proof=json.loads(saved.read_text()))))
""")
    policy.update(db=str(base/"fixed.db"),runtime=str(runtime),allowed={"p/1":[digest]})
    policy["profiles"]["fixed"]=dict(policy["profiles"]["local"],
        fixed=dict(os="linux",isolation="landlock",digest=digest))
    config.write_text(json.dumps(policy))
    opened=request("agent",op="acquire",key="bound",profile="fixed")
    if sys.platform=="linux":
        assert opened["state"]=="ready" and "proof" not in opened["reply"]
        handle=opened["receipt"]
        result=request("agent",op="run",key="bound",space=handle["space"],
                       generation=handle["generation"],sequence=1,digest=digest)
        assert result=={"error":"quarantine"},result
        with sqlite3.connect(policy["db"]) as db:
            rows=db.execute("SELECT payload FROM evidence").fetchall()
            assert len(rows)==1 and "proof" not in json.loads(rows[0][0])
        print("Replayed provider response rejected and proof excluded from evidence")
    else:
        assert opened=={"error":"unsupported"} and not runtime.with_suffix(".proof").exists()
