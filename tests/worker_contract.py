import importlib.util
from pathlib import Path
from unittest.mock import Mock, patch
import subprocess
import json


def load(name):
    spec = importlib.util.spec_from_file_location(name,Path(__file__).parents[1]/"scripts"/(name+".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


worker = load("desktop_worker")

with patch.object(worker.subprocess,"run",return_value=subprocess.CompletedProcess([],0,'{"state":"queued"}')) as send:
    worker.submit(["service"],"one","work.submit")
    frame=send.call_args.kwargs["input"]
    assert frame.endswith("\n") and json.loads(frame)==dict(op="work.submit",key="one")

worker.submit = Mock(side_effect=[dict(state="ready", sequence=1, queueMs=0,reply={}),{},
                                  dict(reply=dict(exit=0)),dict(state="released")])
worker.publish = Mock()
assert worker.run(["binary","config","actor"],"attempt","windows","a"*64)==0
assert [call.args[2] for call in worker.submit.call_args_list]==["acquire","run","export","release"]
worker.publish.assert_called_once()
worker.time.sleep = Mock()
worker.submit = Mock(side_effect=[dict(state="queued"),dict(state="pending"),
                                  dict(state="ready",sequence=1,queueMs=1,reply=None),
                                  dict(reply={"uiMs":10}),{},dict(reply=dict(exit=1)),dict(state="released")])
assert worker.run(["binary","config","actor"],"waiting","ubuntu","b"*64)==1
assert [call.args[2] for call in worker.submit.call_args_list]==["acquire","poll","poll","export","run","export","release"]
worker.submit=Mock(side_effect=[dict(state="queued"),dict(state="running"),dict(state="succeeded"),dict(reply=dict(exit=0))])
worker.time.sleep=Mock()
worker.publish=Mock()
assert worker.route(["client"],"internal","cpu","b"*64)==0
assert [c.args[2] for c in worker.submit.call_args_list]==["work.submit","work.status","work.status","work.result"]
worker.submit=Mock(side_effect=[dict(state="failed"),dict(replies=[dict(exit=19)])])
assert worker.route(["client"],"pair","cpu","b"*64,"a"*64)==1
assert worker.submit.call_args_list[0].kwargs["digests"]==["b"*64,"a"*64]
worker.submit=Mock(return_value=dict(state="uncertain"))
assert worker.route(["client"],"lost","cpu","c"*64)==1
worker.submit.assert_called_once()
print("Worker lifecycle passed")

def observation_contract():
    import sys
    import tempfile
    import time

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        config = root / "policy.json"
        sentinel = root / "broker.py"
        sentinel.write_text("from pathlib import Path\nPath('broker-ran').touch()\nprint('{}')\n")
        scripts = Path(__file__).resolve().parents[1] / "scripts"
        command = [sys.executable, "-I", "-B", str(scripts / "desktop_worker.py"),
                   "--observe", str(sentinel), str(config), "primary"]
        now = time.time_ns() // 1000000
        claim = dict(key="attempt-1", worker="candidate", sourceDigest="a" * 64,
                     profileRevision="b" * 64, toolchainDigest="c" * 64,
                     os="windows", isolation="machine", cpu=2, memoryMiB=256,
                     diskMiB=64, deadlineMs=now + 120000)
        inventory = dict(owner="project/bot", os="windows", isolation="machine",
                         imageDigest="d" * 64, profileRevision="b" * 64,
                         toolchainDigest="c" * 64, cpu=2, memoryMiB=256, diskMiB=64,
                         heartbeatAtMs=now, validUntilMs=now + 120000, availability="ready")
        host = dict(actors={"primary": "project/bot", "other": "project/other"},
                    qaObservers={"candidate": inventory})

        def send(frame=None, actor="primary"):
            config.write_text(json.dumps(host))
            result = subprocess.run([*command[:-1], actor], input=json.dumps(frame or claim),
                                    cwd=root, text=True, capture_output=True, timeout=10)
            assert result.returncode in (0, 1), result.stderr
            return json.loads(result.stdout)

        report = send()
        assert report["mode"] == "observe" and report["dispatch"] is False
        assert report["readiness"] == "eligible" and report["reason"] == "eligible"
        assert report["availability"] == "ready" and report["heartbeatAtMs"] == now
        assert report["imageDigest"] == inventory["imageDigest"]
        assert report["logs"] == ["eligible"]
        assert report["result"] is None and report["cleanup"] == "not_started"
        assert send(dict(reversed(list(claim.items())))) == report

        for field, value in dict(key="attempt-2", sourceDigest="e" * 64,
                                 profileRevision="e" * 64, toolchainDigest="e" * 64,
                                 os="linux", isolation="process", cpu=3, memoryMiB=257,
                                 diskMiB=65, deadlineMs=now + 130000).items():
            assert send(dict(claim, **{field: value}))["leaseKey"] != report["leaseKey"], field
        assert send(dict(claim, profileRevision="e" * 64))["reason"] == "profile_mismatch"
        assert send(dict(claim, toolchainDigest="e" * 64))["reason"] == "toolchain_mismatch"
        assert send(dict(claim, os="linux"))["reason"] == "target_mismatch"
        assert send(dict(claim, cpu=3))["reason"] == "resources"
        assert send(dict(claim, deadlineMs=1))["reason"] == "deadline_expired"
        assert send(dict(claim, op="work.submit")) == {"error": "invalid"}
        assert send(dict(claim, command="never run")) == {"error": "invalid"}
        assert send(dict(claim, cpu=True)) == {"error": "invalid"}
        assert send(dict(claim, worker="unregistered")) == {"error": "missing"}
        assert send(actor="other") == {"error": "missing"}
        host["expires"] = {"primary": 1}
        assert send() == {"error": "denied"}
        host.pop("expires")
        host["controller"] = {"db": str(root / "controller.sqlite"), "workers": {}}
        assert send() == report
        inventory["imageDigest"] = "e" * 64
        assert send()["leaseKey"] != report["leaseKey"]
        inventory["availability"] = "draining"
        assert send()["reason"] == "draining"
        inventory["validUntilMs"] = now
        assert send()["reason"] == "stale"
        host.pop("qaObservers")
        assert send() == {"error": "disabled"}
        assert sorted(file.name for file in root.iterdir()) == ["broker.py", "policy.json"]


observation_contract()
