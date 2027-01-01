import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path("scripts").resolve()))
import controller

host=json.loads(Path(sys.argv[1]).read_text())
policy=host["buildTools"]
needs=policy["owners"]["project1/bot1"]
with tempfile.TemporaryDirectory() as d:
    config=Path(d)/"policy"
    calls=[]
    def check(tools,expected,actor="primary"):
        config.write_text(json.dumps(host))
        packet=dict(op="work.build-preflight",key="sample",tools=tools)
        before=len(calls)
        reply=controller.build_job(config,actor,packet,lambda paths:calls.append(sorted(paths)))
        if expected=="ready":
            assert len(calls)==before+1 and reply["state"]=="ready",reply
        else:
            assert len(calls)==before,reply
            assert reply.get("error")==expected or any(x["status"]==expected for x in reply.get("tools",[])),reply
        if "cargo-deny" in tools:
            assert reply["tools"][-1]["name"]=="cargo-deny" and reply["tools"][-1]["status"]==expected,reply
            assert reply["tools"][-1]["resolution"]=="cargo deny --version",reply
        print("CHECK",expected,json.dumps(reply),len(calls)-before,flush=True)
    check(dict(needs,**{"cargo-deny":"0.18.0"}),"missing")
    check(needs,"denied","second")
    check({},"invalid")
    check(dict(needs,command="1.0.0"),"invalid")
    check(dict(needs,cargo="0.0.1"),"incompatible")
    rust=policy["pins"]["rustc"]
    original=copy.deepcopy(rust)
    rust["sha256"]="0"*64
    check(needs,"unverified")
    rust["path"]=str(Path(d)/"absent")
    check(needs,"missing")
    rust.update(original)
    cargo=policy["pins"]["cargo"]
    bad=Path(d)/"bad"
    bad.write_bytes(b"\x00")
    policy["pins"]["cargo-deny"]=dict(path=str(bad),sha256=hashlib.sha256(bad.read_bytes()).hexdigest())
    check(dict(needs,**{"cargo-deny":"0.18.0"}),"broken")
    del policy["pins"]["cargo-deny"]
    policy["pins"]["cargo"]=rust
    check(needs,"broken")
    policy["pins"]["cargo"]=cargo
    check(needs,"ready")
    assert calls==[["cargo","rustc"]]
    assert "sha256" not in str(controller.request(None,config,"primary",dict(op="work.build-preflight",key="sample",tools=needs)))
print("PASS build readiness, denied, invalid, mismatch, pin, missing, broken, zero blocked callbacks")
