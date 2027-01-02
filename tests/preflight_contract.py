import hashlib
import json
import tempfile
from unittest.mock import patch
from pathlib import Path
import sys

sys.path.insert(0,str(Path("scripts").resolve()))
import preflight
import local

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    payload=b"approved"
    digest=hashlib.sha256(payload).hexdigest()
    store={"store":tmp}
    profile={"disk":1}
    job={"build":digest,"spec":profile}
    (root/digest).write_bytes(payload)
    with patch.object(hashlib,"file_digest",wraps=hashlib.file_digest) as hashes:
        assert preflight.verify(store,[digest,digest],profile) is None
        assert hashes.call_count==1
    assert preflight.verify(store,[digest,"a"*64,"b"*64],profile)=="missing_build"
    (root/digest).write_bytes(b"modified")
    assert preflight.verify(store,[digest],profile)=="digest_mismatch"
    try:
        local.stage(store,job,root)
        raise AssertionError("accepted changed payload")
    except ValueError:
        assert not (root/"payload.exe").exists()
    (root/digest).write_bytes(payload)
    target=local.stage(store,job,root)
    assert target.read_bytes()==payload
    try:
        local.stage(store,job,root)
        raise AssertionError("replaced existing payload")
    except FileExistsError:
        assert target.read_bytes()==payload

names=["one","two"]
good="test one ... ok\ntest two ... ok\ntest result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 1 filtered out; finished in 0.00s\n"
assert preflight.complete(names,3,good)
for text in [good.replace("two","one"),good.replace("two","other"),good.replace("two ... ok","two ... ignored"),
             good.replace("1 filtered","0 filtered"),good.replace("test one ... ok",""),good+good,good.replace("0 ignored","1 ignored")]:
    assert not preflight.complete(names,3,text),text
assert preflight.inventory(names,"one: test\ntwo: test\n")
assert not preflight.inventory(names,"one: test\none: test\n")
for case in [[],[0,0],[0,2],[-1],[True],["one"]]:
    assert not preflight.selection(names,case)
assert preflight.selection(names,[0,1])
items=["a"*64,"b"*64]
host={"suites":{items[0]:["a"],items[1]:["b","c"]},"allowed":{"owner":items}}
for invalid in ([0,1],[[0]],[[0],[]],[[0],[0,0]],[[0],[2]],[[0],True]):
    assert preflight.plan(host,"owner",items,dict(cases=invalid))["error"]=="invalid_selection"
spec=preflight.plan(host,"owner",items,dict(cases=[[0],[1]]))
assert spec["cases"]==[[0],[1]]
row=dict(owner="owner",needs=json.dumps(dict(spec,requires=[])))
assert preflight.authorized(host,row,items)
host["suites"][items[1]].reverse()
assert not preflight.authorized(host,row,items)
print("PASS incomplete, ignored, duplicate, unexpected, filtered and invalid selections")
