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
