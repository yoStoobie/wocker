import io
import os
from pathlib import Path
import stat
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path("scripts").resolve()))
from build_tools import unpack


def check_modes():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, mode in (("hook", 0o106751), ("plain", 0o100666)):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = mode << 16
            archive.writestr(entry, b"fixture")
    data.seek(0)
    with tempfile.TemporaryDirectory() as temp:
        unpack(data, temp)
        hook = Path(temp) / "hook"
        plain = Path(temp) / "plain"
        assert hook.read_bytes() == plain.read_bytes() == b"fixture"
        if os.name == "posix":
            assert stat.S_IMODE(hook.stat().st_mode) & 0o7111 == 0o111
            assert stat.S_IMODE(plain.stat().st_mode) & 0o7111 == 0


if __name__ == "__main__":
    check_modes()
