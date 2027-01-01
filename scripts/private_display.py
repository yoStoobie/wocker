import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time


def exchange(folder,action,value):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(25)
        client.connect(str(folder/"control"))
        client.sendall((json.dumps([action,value])+"\n").encode())
        response=json.loads(client.makefile("rb").readline(100000))
        if response.get("ok") is not True:
            raise RuntimeError("desktop state uncertain")
        return response


def limits(group,job):
    spec=job["spec"]
    minimum=spec["floor"]*1048576
    if job["action"] in ("create","resume"):
        group.mkdir()
        (group/"cpu.max").write_text(f"{spec['cpu']*100000} 100000")
        (group/"cpu.weight").write_text("100")
        (group/"pids.max").write_text("128")
        (group/"memory.swap.max").write_text("0")
        (group/"memory.min").write_text(str(minimum))
        if int((group/"memory.min").read_text())!=minimum:
            raise RuntimeError()
    target=job["charge"]*1048576
    if job["action"]=="reclaim":
        if int((group/"memory.current").read_text())>minimum:
            return {"ok":True,"deferred":True}
        target=minimum
    fd=os.open(group/"memory.max",os.O_WRONLY|os.O_NONBLOCK)
    try:
        os.write(fd,str(target).encode())
    finally:
        os.close(fd)
    if int((group/"memory.max").read_text())!=target or int((group/"memory.current").read_text())>target:
        raise RuntimeError()
    return {"ok":True,"confirmedMiB":target//1048576}


def desktop(host,job,folder,stage):
    action=job["action"]
    if "desktopRoot" not in host or "delegation" not in host:
        return {"unsupported":True}
    image=Path(host["desktopRoot"]).resolve()
    launcher=Path(host.get("launcher","/usr/bin/bwrap"))
    parent=Path(host["delegation"]).resolve()
    group=parent/job["name"]
    if action in ("create","resume"):
        if (not parent.is_relative_to("/sys/fs/cgroup") or parent==Path("/sys/fs/cgroup")
            or not os.access(parent,os.W_OK) or image==Path("/") or not launcher.is_absolute() or not launcher.is_file()
            or launcher.stat().st_uid!=0 or launcher.stat().st_mode & 0o6022
            or any((image/p).is_symlink() or not (image/p).is_dir() for p in ("proc","dev","tmp","incoming"))
            or (image/"session.py").is_symlink() or not (image/"session.py").is_file()
            or any(not (image/"usr/bin"/exe).is_file() for exe in
                   ("python3","Xvfb","xdpyinfo","xdotool","dbus-run-session"))):
            return {"unsupported":True}
        if int((parent/"memory.min").read_text())<host["ram"]*1048576:
            return {"unsupported":True}
        if action=="create":
            folder.mkdir(mode=0o700)
            (folder/"in").mkdir()
            (folder/"state").write_bytes(b"")
        limits(group,job)
        daemon=subprocess.Popen([sys.executable,"-I",__file__,str(folder),str(image),str(group),
                                 str(job["spec"]["disk"]*1048576//2),str(launcher)],
                                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                start_new_session=True)
        for _ in range(150):
            if (folder/"control").exists():
                return exchange(folder,"probe","")
            if daemon.poll() is not None:
                break
            time.sleep(.1)
        raise RuntimeError("startup failed")
    if action in ("burst","reclaim"):
        return limits(group,job)
    if action=="swap":
        if Path(host["store"],job["build"]).stat().st_size>job["spec"]["disk"]*1048576//2-16384:
            raise ValueError()
        exe=stage(host,job,folder/"in")
        try:
            return exchange(folder,action,"")
        finally:
            exe.unlink()
    if action in ("stop","destroy"):
        exchange(folder,"stop","")
        for _ in range(100):
            if "populated 0" in (group/"cgroup.events").read_text() and not (folder/"control").exists():
                group.rmdir()
                if action=="destroy":
                    (folder/"in").rmdir()
                    (folder/"state").unlink()
                    folder.rmdir()
                return {"ok":True}
            time.sleep(.1)
        raise RuntimeError()
    return exchange(folder,action,job["input"])


def supervise(folder,image,group,size,launcher):
    command=[launcher,"--unshare-all","--unshare-user","--die-with-parent","--new-session","--disable-userns",
             "--cap-drop","ALL","--clearenv","--ro-bind",str(image),"/","--proc","/proc","--dev","/dev",
             "--size",size,"--tmpfs","/tmp","--ro-bind",str(folder/"in"),"/incoming",
             "--ro-bind",str(Path(__file__).with_name("interactive.py")),"/session.py",
             "--setenv","PATH","/usr/bin:/bin","--setenv","HOME","/tmp","--setenv","DISPLAY",":9",
             "--setenv","LIBGL_ALWAYS_SOFTWARE","1","--chdir","/tmp",
             "/usr/bin/dbus-run-session","--","/usr/bin/python3","-I","/session.py"]
    def enter():
        (group/"cgroup.procs").write_text(str(os.getpid()))
    child=subprocess.Popen(command,preexec_fn=enter,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                           env={"PATH":"/usr/bin:/bin"})
    control=folder/"control"
    try:
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(control))
            listener.listen(1)
            listener.settimeout(1)
            while child.poll() is None:
                try:
                    conn,_=listener.accept()
                except TimeoutError:
                    continue
                with conn:
                    conn.settimeout(5)
                    action,value=json.loads(conn.makefile("rb").readline(4096))
                    if action=="probe":
                        value=(folder/"state").read_text()
                    child.stdin.write((json.dumps([action,value])+"\n").encode())
                    child.stdin.flush()
                    reply=json.loads(child.stdout.readline(100000))
                    if action=="stop":
                        state=reply.pop("state")
                        if not isinstance(state,str) or len(state.encode())>8192:
                            raise ValueError()
                        (folder/"save").write_text(state)
                        (folder/"save").replace(folder/"state")
                    conn.sendall((json.dumps(reply)+"\n").encode())
                    if action=="stop":
                        break
    finally:
        (group/"cgroup.kill").write_text("1")
        child.wait(timeout=5)
        control.unlink(missing_ok=True)


if __name__=="__main__":
    supervise(*map(Path,sys.argv[1:4]),*sys.argv[4:])
