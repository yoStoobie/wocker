import json
import sys
import time

if __name__ == "__main__" and len(sys.argv) == 1:
    entered = time.time_ns()//1000000
    job = json.load(sys.stdin)
    if job["key"] == "fault":
        sys.exit(1)
    time.sleep(0.01)
    print(json.dumps({"ok": True, "launchMs":entered-job["started"], "confirmedMiB":4096, "result": "synthetic", "exit": 0}))
    sys.exit()

import concurrent.futures
from pathlib import Path
import sqlite3
import subprocess
import tempfile

binary = sys.argv[1]
samples = {}
failures = []


def call(op, key, actor="agent", ok=True, **args):
    before = time.monotonic()
    try:
        result = subprocess.run([binary, config, actor], input=json.dumps(dict(op=op, key=str(key), **args)),
                                capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        db = sqlite3.connect(config.parent/"db", timeout=2)
        print("Timeout", op, key, db.execute("SELECT state,json_extract(record,'$.started') FROM desktops WHERE key=?",(str(key),)).fetchall(),
              "at", time.time_ns()//1000000, flush=True)
        db.close()
        raise
    if (result.returncode == 0) != ok:
        failures.append((op, key))
        raise RuntimeError(op, key, result.stdout, result.stderr)
    if ok:
        duration = time.monotonic() - before
        samples.setdefault(op, []).append(duration)
        data = json.loads(result.stdout)
        if data["reply"] and "launchMs" in data["reply"] and op!="export":
            samples.setdefault("providerLaunch", []).append(data["reply"]["launchMs"]/1000)
        if duration>2:
            print("Slow",op,key,round(duration,3),"provider launch ms",(data["reply"] or {}).get("launchMs"),flush=True)
        if op in ("acquire","poll") and json.loads(result.stdout)["state"]=="ready":
            samples.setdefault("warmResume" if key=="new-run" else "coldReady", []).append(duration)
        return json.loads(result.stdout)


def acquire(key, profile, volume=""):
    return call("acquire", key, profile=profile, volume=volume)["state"]


def release(key):
    call("export", key)
    assert call("release", key)["state"] == "released"


with tempfile.TemporaryDirectory() as directory:
    config = Path(directory) / "host.json"
    profile = dict(cpu=1, ram=4096, disk=32, floor=4096, mode="batch")
    config.write_text(json.dumps(dict(db=str(Path(directory)/"db"), runtime=str(Path(__file__).resolve()),
                                      node="demo", slots=2, cpu=4, ram=8192, disk=96, owner_disk=96,
                                      grace=3, ttl=900, queue=500, allowed={"project/a":["b"*64]},actors={"agent":"project/a","human":"project/a","other":"project/b"},
                                      profiles={"windows":profile, "ubuntu":dict(profile, ram=8192)})))
    assert acquire(1, "windows") == acquire(2, "ubuntu") == "ready"
    assert acquire(3, "ubuntu") == "queued"
    assert acquire("waiting", "ubuntu", "later") == "queued"
    assert call("cancel","waiting")["state"] == "released"
    assert acquire("waiting-again","ubuntu","later") == "queued"
    call("cancel","waiting-again")
    call("status", 1, actor="other", ok=False)
    call("release", 1, ok=False)
    release(1)
    assert call("poll", 3)["state"] == "ready"
    release(2)
    assert call("burst", 3)["chargeMiB"] == 8192
    assert acquire(4, "windows") == "queued"
    assert call("reclaim", 3)["chargeMiB"] == 4096
    assert call("poll", 4)["state"] == "ready"
    release(4)
    release(3)
    assert acquire("dev", "windows", "data") == "ready"
    call("handoff", "dev", target="human")
    call("swap", "dev", sequence=1, digest="a"*64, ok=False)
    call("handoff", "dev", actor="human", target="agent")
    call("disconnect", "dev")
    call("connect", "dev")
    assert call("stop", "dev")["state"] == "stopped"
    call("status", "dev", actor="other", ok=False)
    assert acquire("new-run","windows","data") == "ready"
    assert call("status","new-run")["sequence"] == 4
    call("stop","dev",ok=False)
    assert call("release","new-run")["state"] == "stopped"
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for phase, pair in enumerate([("windows","ubuntu"),("ubuntu","ubuntu"),
                                      ("windows","windows"),("ubuntu","windows")]):
            keys = [f"{phase}-{n}" for n in range(int(sys.argv[2]))]
            start = time.monotonic()
            states = list(pool.map(lambda k: acquire(k, pair[int(k.split("-")[1]) % 2]), keys))
            assert states.count("ready") == 2
            ordered = sorted(keys, key=lambda k: call("status", k)["ticket"])
            active = ordered[:2]
            for key in ordered[2:]:
                old = active.pop(0)
                call("run", old, sequence=1, digest="b"*64)
                then = time.monotonic()
                release(old)
                assert call("poll", key)["state"] == "ready"
                samples.setdefault("handoffWall", []).append(time.monotonic()-then)
                samples.setdefault("queueToReady", []).append(time.monotonic()-start)
                active.append(key)
            list(pool.map(release, active))
    assert acquire("a","windows") == acquire("b","ubuntu") == "ready"
    demand = ["ubuntu"]*12 + ["windows"]*16 + ["ubuntu","windows"]*5
    for i, profile_name in enumerate(demand):
        assert acquire(f"shift-{i}",profile_name) == "queued"
    active = [("a","windows"),("b","ubuntu")]
    for i, profile_name in enumerate(demand):
        old, previous = active.pop(0)
        key = f"shift-{i}"
        then = time.monotonic()
        release(old)
        lease = call("poll", key)
        assert lease["state"] == "ready"
        samples.setdefault(previous+"To"+profile_name, []).append(time.monotonic()-then)
        samples.setdefault("fifoDelay", []).append(lease["queueMs"]/1000)
        active.append((key,profile_name))
    for key,_ in active:
        release(key)
    call("acquire", "fault", profile="ubuntu", ok=False)
    assert call("status", "fault")["state"] == "quarantine"
    print("synthetic provider only", len(failures), "unexpected failures")
    for name, values in samples.items():
        values.sort()
        print(name, len(values), "ms p50/p95/p99/max", *[round(1000*values[int((len(values)-1)*p)],2)
                                                       for p in (.5,.95,.99,1)])
