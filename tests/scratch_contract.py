from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path("scripts").resolve()))
import preflight
from scratch import Space

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    first=Space(root/"a",1)
    second=Space(root/"b",1)
    with first,second:
        first.apply("mkdir","dir",b"")
        first.apply("write","dir/file",b"x"*600000)
        assert (first.root/"dir/file").read_bytes()==b"x"*600000
        for space,op,path,data in [(second,"read","../a/dir/file",b""),(second,"read","dir/file",b""),
                                   (first,"write","dir/two",b"x"*500000),(second,"write","C:/bad",b"x")]:
            try:
                space.apply(op,path,data)
            except (OSError,ValueError):
                pass
            else:
                raise AssertionError(path)
        assert not (first.root/"dir/two").exists()
        assert first.apply("read","dir/file",b"")==b"x"*600000
        second.apply("write","other",b"y"*500000)
        assert first.peak<=1048576
    assert not list(root.iterdir())
print("PASS sibling isolation, real file, aggregate quota before write and cleanup")
names=["alpha","beta"]
bad="test alpha ... FAILED\ntest beta ... ok\ntest result: FAILED. 1 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0s\n"
assert preflight.failure(names,2,bad,101)=="assertion"
assert preflight.failure(names,2,bad.replace("test beta ... ok",""),101)=="incomplete"
assert preflight.failure(names,2,bad+"Os { code: 5, kind: PermissionDenied, message: \"Access is denied.\" }",101)=="environment"
assert preflight.failure(names,2,"",125)=="incomplete"
print("PASS environment, assertion and incomplete")
