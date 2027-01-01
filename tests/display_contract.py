import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import gi
gi.require_version("GdkPixbuf","2.0")
from gi.repository import GdkPixbuf

binary,rootfs,launcher,base=map(Path,sys.argv[1:5])
base.mkdir(mode=0o700)
store=base/"store"
store.mkdir()
root=base/"runs"
config=base/"config.json"
group=Path("/sys/fs/cgroup"+Path("/proc/self/cgroup").read_text().strip().split("::")[1])
assert group.name.endswith(".service") and group.stat().st_uid==os.getuid()!=0
(group/"broker").mkdir()
(group/"broker/cgroup.procs").write_text(str(os.getpid()))
(group/"cgroup.subtree_control").write_text("+cpu +memory +pids")
listener=socket.socket()
listener.bind(("127.0.0.1",0))
listener.listen(1)
os.environ["TITAN_CANARY"]="hidden"
marker=base/"private"
marker.write_text("outside")
seq={}
times={}


tauri=sys.argv[5:6]==["tauri"]


def build(owner,version):
    if tauri:
        body=Path(sys.argv[5+version]).read_bytes()
        digest=hashlib.sha256(body).hexdigest()
        if not (store/digest).exists():
            (store/digest).write_bytes(body)
        return digest
    source=Path(__file__).with_name("window.py").read_text()
    code=source.replace("OWNER",owner).replace("VERSION",str(version)).replace("PORT",str(listener.getsockname()[1])).replace("PRIVATE",str(marker))
    digest=hashlib.sha256(code.encode()).hexdigest()
    (store/digest).write_text(code)
    return digest


def call(op,key,actor=None,deny=False,**fields):
    start=time.monotonic()
    req=dict(op=op,key=key,sequence=seq.get(key,0),**fields)
    p=subprocess.run([binary,config,actor or key[0]],input=json.dumps(req),text=True,capture_output=True,timeout=50)
    elapsed=round(1000*(time.monotonic()-start),1)
    if bool(p.returncode)!=deny:
        raise RuntimeError(op,key,p.stderr,p.stdout[:120])
    if deny:
        print("denied",op,key,actor)
        return
    response=json.loads(p.stdout)
    seq[key]=response["sequence"]
    print(op,key,response["state"],elapsed,response["queueMs"],response["chargeMiB"],flush=True)
    times.setdefault(op,[]).append(elapsed)
    return response


def acquire(k):
    return call("acquire",k,profile="ui",volume="work" if k.startswith("a") else "")["state"]


def capture(k,actor=None):
    pic=base64.b64decode(call("screen",k,actor)["reply"]["png"],validate=True)
    loader=GdkPixbuf.PixbufLoader.new_with_type("png")
    loader.write(pic)
    loader.close()
    image=loader.get_pixbuf()
    assert (image.get_width(),image.get_height())==(320,200)
    off=100*image.get_rowstride()+150*image.get_n_channels()
    color=tuple(image.get_pixels()[off:off+3])
    return color,pic


def screen(k,expected,actor=None):
    color,pic=capture(k,actor)
    print("pixel",k,color,flush=True)
    assert all(abs(a-b)<12 for a,b in zip(color,expected)),(color,expected)
    (base/(k+str(seq[k])+".png")).write_bytes(pic)


def dispose(k):
    call("export",k)
    assert call("release",k)["state"]=="released"


apps={k:[build(k,v) for v in (1,2)] for k in "abcd"}
config.write_text(json.dumps(dict(db=str(base/"db"),root=str(root),store=str(store),
    runtime=str(binary.parent/"scripts/local.py"),node="local",slots=2,cpu=2,ram=2048,disk=1024,
    desktopRoot=str(rootfs),launcher=str(launcher),delegation=str(group),owner_disk=256,
    grace=30,ttl=180,queue=16,actors={**{k:"p/"+k for k in apps},"human":"p/a"},
    allowed={"p/"+k:v for k,v in apps.items()},
    profiles={"ui":dict(mode="desktop",cpu=1,floor=512,ram=1024,disk=256 if tauri else 128)})))
red,blue,green,yellow=(255,0,0),(0,0,255),(0,255,0),(255,255,0)
if tauri:
    assert len(sys.argv)==8 and apps["b"][0]!=apps["b"][1]
    keys=[k+str(i) for i in range(3) for k in "bc"]

    def swap(pair):
        k,index,initial=pair
        started=time.monotonic()
        call("swap",k,digest=apps[k[0]][index])
        expect(k,(blue,yellow)[index])
        elapsed=round(1000*(time.monotonic()-started),1)
        times.setdefault("initialFrame" if initial else "replacementFrame",[]).append(elapsed)

    def expect(k,color):
        deadline=time.monotonic()+8
        while True:
            actual,pic=capture(k)
            if all(abs(a-b)<12 for a,b in zip(actual,color)):
                print("verified",k,actual,flush=True)
                (base/(k+str(seq[k])+".png")).write_bytes(pic)
                return
            if time.monotonic()>=deadline:
                raise RuntimeError("render",k,actual,color)
            time.sleep(.05)

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(acquire,keys[:2]))==["ready","ready"]
        starts={}
        for k in keys[2:]:
            starts[k]=time.monotonic()
            assert acquire(k)=="queued"
        call("screen",keys[0],"c",deny=True)
        for i in range(0,len(keys),2):
            pair=keys[i:i+2]
            if i:
                for k in pair:
                    assert call("poll",k)["state"]=="ready"
                    times.setdefault("queueReady",[]).append(round(1000*(time.monotonic()-starts[k]),1))
                times.setdefault("pairHandoff",[]).append(round(1000*(time.monotonic()-start),1))
            for step in range(5):
                list(pool.map(swap,[(pair[0],step%2,step==0),(pair[1],1-step%2,step==0)]))
                target,other=pair[step%2],pair[1-step%2]
                call("input",target,target=json.dumps("z"))
                expect(target,green)
                expect(other,yellow)
                print("usage",*[int(p.read_text()) for p in group.glob("titan-*/memory.current")],flush=True)
            list(pool.map(lambda k:call("export",k),pair))
            start=time.monotonic()
            assert all(r["state"]=="released" for r in pool.map(lambda k:call("release",k),pair))
            assert not list(group.glob("titan-*")) and not list(root.iterdir())
    print("TAURI PASS",json.dumps(times))
    sys.exit(0)

if sys.argv[5:]==["recovery"]:
    assert acquire("a")=="ready"
    owned,=group.glob("titan-*")
    assert (root/owned.name/"control").is_socket()
    assert acquire("b")=="ready"
    assert acquire("c")=="queued"
    (owned/"cgroup.kill").write_text("1")
    for _ in range(100):
        if "populated 0" in (owned/"cgroup.events").read_text():
            break
        time.sleep(.05)
    assert "populated 0" in (owned/"cgroup.events").read_text()
    call("connect","a",deny=True)
    assert call("status","a")["state"]=="quarantine"
    assert call("poll","c")["state"]=="queued"
    call("swap","b",digest=apps["b"][0])
    screen("b",blue)
    dispose("b")
    assert call("poll","c")["state"]=="ready"
    dispose("c")
    assert (root/owned.name/"state").exists()
    assert call("status","a")["state"]=="quarantine"
    print("RECOVERY PASS isolated loss, preserved state, held charge and sibling continuity")
    sys.exit(0)

if sys.argv[5:]==["pressure"]:
    keys=[k+str(i) for i in range(6) for k in "bc"]
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(acquire,keys[:2]))==["ready","ready"]
        starts={}
        for k in keys[2:]:
            starts[k]=time.monotonic()
            assert acquire(k)=="queued"
        for i in range(0,len(keys),2):
            pair=keys[i:i+2]
            if i:
                for k in pair:
                    assert call("poll",k)["state"]=="ready"
                    times.setdefault("waitReady",[]).append(round(1000*(time.monotonic()-starts[k]),1))
                times.setdefault("pairHandoff",[]).append(round(1000*(time.monotonic()-start),1))
            def cycle(k):
                first=time.monotonic()
                call("swap",k,digest=apps[k[0]][0])
                screen(k,blue)
                times.setdefault("firstFrame",[]).append(round(1000*(time.monotonic()-first),1))
                call("input",k,target=json.dumps("z"))
                screen(k,green)
                call("swap",k,digest=apps[k[0]][1])
                screen(k,yellow)
                call("export",k)
            list(pool.map(cycle,pair))
            print("peak bytes",*[int(p.read_text()) for p in group.glob("titan-*/memory.peak")])
            start=time.monotonic()
            assert all(r["state"]=="released" for r in pool.map(lambda k:call("release",k),pair))
            assert not list(group.glob("titan-*")) and not list(root.iterdir())
    print("PRESSURE PASS",json.dumps(times))
    sys.exit(0)

with ThreadPoolExecutor(2) as pool:
    assert list(pool.map(acquire,"ab"))==["ready","ready"]
    assert call("burst","a")["chargeMiB"]==1024
    assert call("reclaim","a")["chargeMiB"]==512
    assert acquire("c")==acquire("d")=="queued"
    call("screen","a","b",deny=True)
    call("swap","b",digest=apps["a"][0],deny=True)
    list(pool.map(lambda k:call("swap",k,digest=apps[k][0]),"ab"))
    time.sleep(.25)
    screen("a",red)
    screen("b",blue)
    call("input","a",target=json.dumps("z"))
    time.sleep(.2)
    screen("a",green)
    screen("b",blue)
    call("handoff","a",target="human")
    call("input","a",target=json.dumps("z"),deny=True)
    call("disconnect","a","human")
    call("connect","a","human")
    screen("a",green,"human")
    call("handoff","a","human",target="a")
    call("swap","a",digest=apps["a"][1])
    time.sleep(.2)
    screen("a",yellow)
    start=time.monotonic()
    dispose("b")
    assert call("poll","d")["state"]=="queued"
    assert call("poll","c")["state"]=="ready"
    print("handoff ms",round(1000*(time.monotonic()-start),1))
    assert call("stop","a")["state"]=="stopped"
    assert call("poll","d")["state"]=="ready"
    list(pool.map(dispose,"cd"))
    assert acquire("a2")=="ready"
    call("swap","a2",digest=apps["a"][1])
    time.sleep(.2)
    screen("a2",yellow)
    assert call("stop","a2")["state"]=="stopped"
assert not list(group.glob("titan-*"))
assert len(list(root.iterdir()))==1
assert next(root.glob("*/state")).read_text()=="a"
assert not list(root.glob("*/control"))
assert marker.read_text()=="outside"
print("PASS two displays, isolated input, network, state, FIFO, cleanup",times)
