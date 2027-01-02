import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from reliability import Deadline


def submit(endpoint, key, op, timeout=1800, **args):
    result = subprocess.run(endpoint,
                            input=json.dumps(dict(key=key, op=op, **args))+"\n", capture_output=True,
                            text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError("Broker refused " + op)
    return json.loads(result.stdout)


def publish(receipt):
    data = json.dumps(receipt, ensure_ascii=True).encode()
    name = "qa-output-000000.bin"
    digest = hashlib.sha256(data).hexdigest()
    with open(name, "xb") as file:
        file.write(data)
    with open("titan-output.json", "x") as file:
        json.dump(dict(version=1, files=[dict(name=name, path=name, size=len(data), sha256=digest)],
                       outputs={"result.json":dict(size=len(data), sha256=digest, chunks=[name])}), file)


def run(endpoint, key, profile, digest):
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError()
    deadline = time.monotonic() + 900
    lease = submit(endpoint, key, "acquire", profile=profile)
    while lease["state"] in ("queued","pending"):
        if time.monotonic() > deadline:
            if lease["state"] == "queued":
                submit(endpoint, key, "cancel")
            raise TimeoutError()
        time.sleep(1)
        lease = submit(endpoint, key, "poll")
    if lease["state"] != "ready" or lease["sequence"] != 1:
        raise RuntimeError("Attempt requires reconciliation")
    if lease["reply"] is None:
        lease["reply"] = submit(endpoint, key, "export")["reply"]
    submit(endpoint, key, "run", sequence=lease["sequence"], digest=digest)
    evidence = submit(endpoint, key, "export")
    released = submit(endpoint, key, "release")
    if released["state"] != "released":
        raise RuntimeError("Unconfirmed release")
    publish(dict(profile=profile, digest=digest, queueMs=lease["queueMs"], boot=lease["reply"],
                 evidence=evidence, cleanup=released))
    return 0 if evidence["reply"]["exit"] == 0 else 1


def route(endpoint,key,capability,digest,*rest):
    build=dict(digests=[digest,*rest]) if rest else dict(digest=digest)
    deadline=Deadline(180,900)
    job=submit(endpoint,key,"work.submit",timeout=deadline.remaining(),requires=[capability],**build)
    while job.get("state") in ("queued","admitting","running","cleanup","cancelling"):
        metrics=job.get("metrics",{})
        marker=(job["state"],metrics.get("progressAt"),metrics.get("completed"),metrics.get("probes"))
        if not deadline.observe(marker):
            if job["state"] in ("queued","admitting"):
                submit(endpoint,key,"work.cancel",timeout=10)
            return 1
        time.sleep(min(.2,deadline.remaining()))
        if deadline.remaining():
            try:
                job=submit(endpoint,key,"work.status",timeout=deadline.remaining())
            except subprocess.TimeoutExpired:
                if job["state"] in ("queued","admitting"):
                    submit(endpoint,key,"work.cancel",timeout=10)
                return 1
    if job.get("state") not in ("succeeded","failed"):
        return 1
    if not deadline.remaining():
        return 1
    result=submit(endpoint,key,"work.result",timeout=deadline.remaining())
    if "reply" not in result and "replies" not in result:
        return 1
    publish(result)
    return 0 if job["state"]=="succeeded" else 1


if __name__ == "__main__":
    if sys.argv[1]=="--observe":
        try:
            raw=sys.stdin.buffer.read(8193)
            if len(raw)>8192:
                raise ValueError()
            packet=json.loads(raw)
            if not isinstance(packet,dict) or "op" in packet:
                raise ValueError()
            client=[sys.executable,"-I","-B",str(Path(__file__).with_name("service.py")),*sys.argv[2:5]]
            report=submit(client,packet.pop("key"),"work.observe",timeout=10,**packet)
        except (KeyError,TypeError,ValueError):
            report={"error":"invalid"}
        except (OSError,RuntimeError,subprocess.SubprocessError):
            report={"error":"unavailable"}
        print(json.dumps(report))
        sys.exit(int("error" in report))
    if sys.argv[1]=="--controller":
        client=[sys.executable,"-I",str(Path(__file__).with_name("service.py")),*sys.argv[2:5]]
        sys.exit(route(client,*sys.argv[5:]))
    sys.exit(run(sys.argv[1:4],*sys.argv[4:]))
