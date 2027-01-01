import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile

base = Path(__file__).parents[1]
module = importlib.util.spec_from_file_location("home",base/"scripts"/"home.py")
home = importlib.util.module_from_spec(module)
module.loader.exec_module(home)
with tempfile.TemporaryDirectory() as directory:
    path = Path(directory)
    source = sqlite3.connect(path/"original")
    first, second = sorted((base/"migrations"/"desktop").glob("*.sql"))
    source.executescript(first.read_text())
    for n, owner in enumerate(["p/a","p/b","q/a"]):
        record = dict(volume="work",profile="ubuntu",state="stopped",ticket=n,seq=5,
                      key="old",expires=123,vm=100+n,controller="private")
        record["name"] = f"guest-{n}"
        source.execute("INSERT INTO desktops VALUES(?,?,?,?,?)",(owner,"old",n,"stopped",json.dumps(record)))
    source.commit()
    db = sqlite3.connect(path/"ledger")
    source.backup(db)
    db.executescript(second.read_text())
    assert source.execute("PRAGMA user_version").fetchone()==(1,)
    assert db.execute("PRAGMA user_version").fetchone()==(2,)
    assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
    assert db.execute("PRAGMA foreign_key_check").fetchall()==[]
    source.close()
    db.close()
    host = path/"config"
    host.write_text(json.dumps(dict(db=str(path/"ledger"),actors={"client":"p/a"})))
    request = dict(version=1,project="p",principal="a",actor="client",request=dict(op="workspaces"))
    answer = home.dispatch("unused",host,request)
    assert len(answer["items"])==1 and answer["items"][0]["volume"]=="work"
    assert "vm" not in answer["items"][0] and "controller" not in answer["items"][0]
    for field,value in [("principal","b"),("project","q"),("actor","other"),("version",2)]:
        try:
            home.dispatch("unused",host,{**request,field:value})
        except ValueError:
            continue
        raise AssertionError(field)
    print("Home workspace isolation and redaction passed")
