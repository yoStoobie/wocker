import hashlib
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path("scripts").resolve()))
import controller

binary,probe,payload,empty=map(Path,sys.argv[1:])
with tempfile.TemporaryDirectory() as directory:
    root=Path(directory)
    cfg=root/"policy"
    def stage(path):
        blob=path.read_bytes()
        digest=hashlib.sha256(blob).hexdigest()
        (root/digest).write_bytes(blob)
        return digest
    build=stage(payload)
    check=stage(probe)
    host=json.loads(Path("examples/local.json").read_text())
    host.update(db=str(root/"broker"),root=str(root/"runs"),store=str(root),
                runtime=str(Path("scripts/local.py").resolve()),suites={build:["quota","unexpected_value"]},
                controller=dict(db=str(root/"jobs"),workers=dict(native=dict(profile="local",capabilities=["cpu"]))))
    host["allowed"]["project1/bot1"]=[build]
    def api(op,key,**args):
        return controller.request(binary,cfg,"primary",dict(op="work."+op,key=key,**args))
    cfg.write_text(json.dumps(host))
    args=dict(digest=build,cases=[0])
    assert api("submit","none",scratchMiB=1,**args)["error"]=="scratch_unsupported"
    host["scratch"]=dict(builds=[build],probe=check,limitMiB=1)
    cfg.write_text(json.dumps(host))
    assert api("submit","none",**args)["error"]=="scratch_required"
    assert api("submit","too_big",scratchMiB=2,**args)["error"]=="scratch_insufficient"
    for key,i in [("quota",0),("failure",1)]:
        assert api("submit",key,digest=build,cases=[i],scratchMiB=1)["state"]=="queued"
    controller.pump(binary,cfg,"--drain")
    for key in ["quota","failure"]:
        result=api("result",key)
        print(key,api("status",key),result.get("reply",{}).get("result","")[-550:],flush=True)
        if key=="quota":
            assert result["state"]=="succeeded" and 600000<=result["metrics"]["scratchPeakBytes"]<=1048576
        else:
            assert result["reason"]=="assertion"
    host["scratch"]["probe"]=stage(empty)
    cfg.write_text(json.dumps(host))
    assert api("submit","invalid_probe",scratchMiB=1,**args)["state"]=="queued"
    controller.pump(binary,cfg,"--drain")
    blocked=api("status","invalid_probe")
    assert blocked["reason"]=="scratch_preflight" and blocked["metrics"]["completed"]==0,blocked
    assert not list((root/"runs").iterdir())
    print("PASS scratch requirement, admission, quota, probe failure, classification and cleanup")
