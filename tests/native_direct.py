from pathlib import Path
import os
import shutil
import socket
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    folder = root/"test"
    folder.mkdir()
    (root/"sibling").mkdir()
    (root/"sibling/private").write_text("denied")
    exe = folder/"payload.exe"
    shutil.copy(sys.argv[1],exe)
    listener=socket.socket()
    listener.bind(("127.0.0.1",0))
    listener.listen(1)
    state="5:"+str(listener.getsockname()[1])
    if os.name=="nt":
        sys.path.insert(0,str(Path("scripts").resolve()))
        from native_windows import windows_run
        code,data=windows_run(exe,128,state)
    else:
        process=subprocess.run([sys.executable,"-I",str(Path("scripts/native_linux.py").resolve()),str(exe),"128"],
                               env={"TITAN_STATE":state},stdout=subprocess.PIPE,stdin=subprocess.DEVNULL,
                               cwd=folder,timeout=20)
        code,data=process.returncode,process.stdout
    listener.close()
    print("isolated executable",code,data[:32])
    assert code==0 and data==b"6"
