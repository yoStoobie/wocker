import errno
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path("scripts").resolve()))
from scratch import Space


def denied(space,src,dest):
    try:
        space.apply("rename",src,dest.encode())
    except (ValueError,OSError):
        return
    raise AssertionError((src,dest))


with tempfile.TemporaryDirectory() as tmp:
    with Space(Path(tmp)/"a",1) as a,Space(Path(tmp)/"b",1) as b:
        a.apply("mkdir","dir",b"")
        b.apply("write","peer",b"private")
        a.apply("write","stage",b"x"*600000)
        a.apply("write","dir/old",b"y"*400000)
        before=a.peak
        for invalid in ("../b/peer","/peer","dir/../stage","D:/peer","","dir/CON","dir/absent/file"):
            denied(a,"stage",invalid)
            denied(a,invalid,"dir/old")
        denied(a,"stage","dir")
        with patch("os.replace",side_effect=OSError(errno.EXDEV,"cross-device")) as replace:
            denied(a,"stage","dir/old")
            replace.assert_called_once()
        assert b.apply("read","peer",b"")==b"private"
        assert a.apply("read","stage",b"")==b"x"*600000
        assert a.apply("read","dir/old",b"")==b"y"*400000
        try:
            a.apply("write","third",b"z"*80000)
        except OSError as exc:
            assert exc.errno==errno.ENOSPC
        else:
            raise AssertionError()
        identity=(a.root/"stage").stat().st_ino
        with patch("os.replace",wraps=os.replace) as replace:
            a.apply("rename","stage",b"dir/old")
            replace.assert_called_once_with(a.root/"stage",a.root/"dir/old")
        assert (a.root/"dir/old").stat().st_ino==identity
        assert a.peak==before and not (a.root/"stage").exists()
        a.apply("write","third",b"z"*80000)
        a.apply("rename","dir/old",b"final")
        assert (a.root/"final").read_bytes()==b"x"*600000
        assert not (a.root/"dir/old").exists()
        assert a.peak==before
        a.apply("rename","dir",b"moved")
        assert (a.root/"moved").is_dir()
    assert not list(Path(tmp).iterdir())
print("PASS atomic replacement, move, path and sibling denial, no fallback, quota and cleanup")
