import hashlib
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import uuid
import zipfile

sys.path.insert(0,str(Path("scripts").resolve()))
import controller


def archive(name,files):
    path=root/name
    with zipfile.ZipFile(path,"w") as z:
        for filename,data in files.items():
            z.writestr(filename,data)
    return dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def submit(actor="a",lock=b"one",version="1.0.0"):
    recipe=dict(source=archive("src.zip",{"fixture.js":"pass","lock":lock}),
                locks={"lock":hashlib.sha256(lock).hexdigest()},cache=seed,
                tools={"node":version},steps=[["fixture.js"]])
    host["jobs"]={owner:{"verify":recipe} for owner in host["actors"].values()}
    config.write_text(json.dumps(host))
    packet=dict(op="work.job",key=uuid.uuid4().hex,recipe="verify")
    selection=({"state":"ready","worker":"local"},{"node":python})
    with patch.object(controller.routing,"select",return_value=selection):
        return controller.request(None,config,actor,packet)["output"]


with tempfile.TemporaryDirectory() as directory:
    root=Path(directory).resolve()
    python=Path(sys.executable)
    pins={"node":{"sha256":hashlib.sha256(python.read_bytes()).hexdigest()}}
    seed=archive("deps.zip",{"cargo/seed":"private"})
    config=root/"policy.json"
    host=dict(actors={"a":"project/a","b":"project/b"},slots=1,jobCache=str(root/"cache"),
              controller=dict(db=str(root/"db"),workers={"local":{"pins":pins}}))
    assert submit()["cache"]=="cold"
    cached,=(root/"cache").iterdir()
    assert submit()["cache"]=="hit"
    assert submit("b")["cache"]=="cold"
    assert submit(lock=b"two")["cache"]=="cold"
    assert submit(version="2.0.0")["cache"]=="cold"
    for field in ("system","machine"):
        with patch.object(controller.platform,field,return_value="other"):
            assert submit()["cache"]=="cold"
    assert submit()["cache"]=="hit"
    cached.write_bytes(b"changed")
    assert submit()==dict(state="blocked",reason="cache_integrity",starts=0)
    print("PASS owner, lock, version, OS, architecture and tampered cache")
