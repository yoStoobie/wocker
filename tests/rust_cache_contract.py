import hashlib
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path("scripts").resolve()))
import rust_cache as cache

with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    source=root/"source"
    source.mkdir()
    (source/"Cargo.lock").write_bytes(b"lock")
    (source/"lib.rs").write_bytes(b"first")
    tools={"cargo":source/"Cargo.lock","rustc":source/"Cargo.lock"}
    recipe=dict(source=str(source),image="sdk1",package="demo",target="x86_64-unknown-linux-gnu",
                binaries=str(root/"shared"),dependencies=str(root/"local"),env={})
    calls=[]
    stamps=[]
    def compile_test(paths,plan,workspace,target):
        calls.append(target)
        stamps.append((workspace/"Cargo.lock").stat().st_mtime_ns)
        out=target/"test"
        out.write_bytes((workspace/"lib.rs").read_bytes())
        out.chmod(0o700)
        return out,0

    def run(owner="p/a",worker="one",binary=True,deps=True):
        store=root/worker
        store.mkdir(exist_ok=True)
        return cache.prepare(owner,recipe,tools,store,binary,deps)

    with patch.object(cache,"compile_test",compile_test):
        run(binary=False,deps=False)
        run(binary=False,deps=False)
        assert calls[0]!=calls[1] and not (root/"shared").exists() and not (root/"local").exists()
        first=run()
        assert first["binary"]=="miss"
        imported=(first["input"],root/"one"/first["digest"])
        (root/"remote").mkdir()
        remote=cache.prepare("p/a",recipe,tools,root/"remote",True,False,imported)
        assert remote["binary"]=="hit" and remote["compileMs"]==0
        assert cache.prepare("p/b",recipe,tools,root/"remote",True,False,imported)["reason"]=="incompatible"
        with patch.dict(recipe,target="x86_64-unknown-linux-musl"):
            assert cache.prepare("p/a",recipe,tools,root/"remote",True,False,imported)["reason"]=="incompatible"
        with patch.object(cache.platform,"system",return_value="other"):
            assert cache.prepare("p/a",recipe,tools,root/"remote",True,False,imported)["reason"]=="incompatible"
        compiler=root/"other-rustc"
        compiler.write_bytes(b"changed")
        with patch.dict(tools,rustc=compiler):
            assert cache.prepare("p/a",recipe,tools,root/"remote",True,False,imported)["reason"]=="incompatible"
        second=run(worker="two")
        assert second["binary"]=="hit" and len(calls)==3
        assert (root/"two"/second["digest"]).read_bytes()==b"first"
        entry=root/"shared"/first["input"]
        original=entry/first["digest"]
        foreign=entry/hashlib.sha256(b"foreign").hexdigest()
        original.rename(root/"saved")
        foreign.write_bytes(b"foreign")
        foreign.chmod(0o700)
        assert run(worker="three")["reason"]=="integrity"
        assert not list((root/"three").iterdir())
        foreign.unlink()
        (root/"saved").rename(original)
        binding=entry/"binding"
        prior=binding.read_bytes()
        binding.write_bytes(b"0"*64+prior[64:])
        assert run(worker="three")["reason"]=="integrity"
        assert not list((root/"three").iterdir())
        binding.write_bytes(prior)
        if sys.platform!="win32":
            binary=root/"two"/second["digest"]
            binary.chmod(0o600)
            assert run(worker="two")["reason"]=="permissions"
            binary.chmod(0o700)
            entry=root/"shared"/first["input"]/first["digest"]
            entry.chmod(0o4755)
            assert run(worker="three")["reason"]=="permissions"
            assert not list((root/"three").iterdir())
            entry.chmod(0o700)
        (source/"lib.rs").write_bytes(b"second")
        assert cache.prepare("p/a",recipe,tools,root/"remote",True,False,imported)["reason"]=="incompatible"
        assert run()["binary"]=="miss" and calls[-1]==calls[-2]
        assert stamps[-1]==stamps[-2]
        assert (root/"one"/hashlib.sha256(b"second").hexdigest()).read_bytes()==b"second"
        run(binary=False)
        assert calls[-1]==calls[-2]
        assert run("p/b")["binary"]=="miss" and calls[-1]!=calls[-2]
        recipe["image"]="sdk2"
        assert run(deps=False)["binary"]=="miss"
        recipe["image"]="sdk1"
        (source/"lib.rs").write_bytes(b"first")
        entry=next((root/"shared").rglob(first["digest"]))
        entry.write_bytes(b"damaged")
        assert run(worker="three")["reason"]=="integrity"
        assert not list((root/"three").iterdir())
        (source/"lib.rs").write_bytes(b"third")
        def competing(*args):
            assert run(worker="two")["reason"]=="busy"
            return compile_test(*args)
        with patch.object(cache,"compile_test",competing):
            assert run()["digest"]==hashlib.sha256(b"third").hexdigest()
        assert run()["binary"]=="hit"

    config=root/"config"
    host=dict(actors={"primary":"p/a"},controller={"db":str(root/"db")},store=str(root/"one"),
              buildTools={"owners":{"p/a":dict.fromkeys(["cargo","rustc","rust-std"],"1.90.0")}})
    config.write_text(json.dumps(host))
    with patch.object(sys,"argv",["rust_cache.py",str(config),"primary","--binaries"]), \
         patch.object(cache.controller.build_tools,"inspect",return_value=({"state":"ready"},tools)), \
         patch.object(cache,"compile_test",side_effect=AssertionError):
        assert cache.main()==1
        host["rustTests"]={"p/a":recipe}
        config.write_text(json.dumps(host))
        assert cache.main()==0
        assert "allowed" not in json.loads(config.read_text())
