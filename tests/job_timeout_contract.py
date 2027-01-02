import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import zipfile

sys.path.insert(0,str(Path("scripts").resolve()))
import controller


def check(node,version,checksum):
    with tempfile.TemporaryDirectory() as d:
        root=Path(d).resolve()
        marker=root/"started"
        def archive(name,files):
            p=root/name
            with zipfile.ZipFile(p,"w") as z:
                for k,v in files.items():
                    z.writestr(k,v)
            return dict(path=str(p),sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        files={"lock":"locked","ok.mjs":"process.exit(0)",
               "hold.mjs":"""import {spawn} from 'node:child_process'
spawn(process.execPath,['child.mjs',process.argv[2]],{stdio:'inherit'})
setInterval(()=>{},1000)""",
               "child.mjs":"""import {openSync,writeFileSync} from 'node:fs'
const fd=openSync('held','w')
writeFileSync(process.argv[2],process.cwd())
setInterval(()=>writeFileSync(process.argv[2]+'.alive','live'),100)"""}
        tools=dict(node=version)
        job=dict(tools=tools,source=archive("src.zip",files),cache=archive("deps.zip",{}),
                 locks=dict(lock=hashlib.sha256(b"locked").hexdigest()),timeoutSeconds=4,
                 steps=[["hold.mjs",str(marker)],["ok.mjs"]])
        pins=dict(node=dict(path=str(node),sha256=checksum))
        cfg=root/"policy"
        host=dict(actors={"a":"one"},jobs={"one":{"hold":job,"ok":dict(job,steps=[["ok.mjs"]])}},
                  slots=1,cpu=1,ram=512,disk=512,profiles=dict(p=dict(mode="batch",floor=512,disk=512,cpu=1)),
                  jobCache=str(root/"cache"),controller=dict(db=str(root/"db"),workers=dict(w=dict(profile="p",capabilities=[],pins=pins))),
                  buildTools=dict(owners={"one":tools}))
        cfg.write_text(json.dumps(host))
        def submit(name):
            return controller.request(None,cfg,"a",dict(op="work.job",key=name,recipe=name))
        result=submit("hold")
        assert result["state"]=="failed" and result["reason"]=="timeout",result
        assert len(result["output"]["steps"])==1 and result["output"]["steps"][0]["exit"]==124
        assert not Path(marker.read_text()).parent.exists()
        alive=root/"started.alive"
        alive.unlink()
        assert submit("hold")["duplicate"]
        assert submit("ok")["state"]=="completed"
        time.sleep(.4)
        assert not alive.exists()
        print("TIMEOUT_PASS",flush=True)
