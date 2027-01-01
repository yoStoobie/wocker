import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def launch(command):
    return subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,start_new_session=True)


def main():
    os.environ["TITAN_VOLUME"]="/tmp/work"
    volume=Path("/tmp/work")
    volume.mkdir(mode=0o700)
    record=volume/"state"
    display=launch(["Xvfb",":9","-screen","0","1280x800x24","-nolisten","tcp","-noreset"])
    for _ in range(100):
        if display.poll() is not None:
            raise RuntimeError()
        if subprocess.run(["xdpyinfo"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:
            break
        time.sleep(.05)
    wm=launch(["openbox"]) if Path("/usr/bin/openbox").exists() else None
    app=None
    for line in sys.stdin:
        op,value=json.loads(line)
        started=time.monotonic()
        answer={"ok":True,"interactive":True,"gpu":False}
        if op=="probe":
            if not record.exists():
                record.write_text(value)
        elif op=="swap":
            if app and app.poll() is None:
                app.terminate()
                app.wait(timeout=5)
            app=launch(["/incoming/payload.exe"])
            windows=subprocess.check_output(["xdotool","search","--sync","--onlyvisible","--pid",str(app.pid)],
                                            timeout=15).splitlines()
            if wm is None:
                subprocess.run(["xdotool","windowfocus",windows[0]],check=True,timeout=3)
            if app.poll() is not None:
                raise RuntimeError()
        elif op=="input":
            event=json.loads(value)
            if type(event) is list and len(event)==2 and all(type(v) is int for v in event) and 0<=event[0]<1280 and 0<=event[1]<800:
                command=["mousemove",str(event[0]),str(event[1]),"click","1"]
            elif isinstance(event,str) and 0<len(event)<=256:
                command=["type","--",event]
            else:
                raise ValueError()
            subprocess.run(["xdotool",*command],check=True,timeout=5,stdout=subprocess.DEVNULL)
        elif op=="screen":
            if Path("/usr/bin/import").exists():
                image=subprocess.check_output(["import","-window","root","-resize","320x200","-colors","64","png8:-"],timeout=5)
            else:
                import gi
                gi.require_version("Gdk","3.0")
                from gi.repository import Gdk, GdkPixbuf
                pixels=Gdk.pixbuf_get_from_window(Gdk.get_default_root_window(),0,0,1280,800)
                _,image=pixels.scale_simple(320,200,GdkPixbuf.InterpType.BILINEAR).save_to_bufferv("png",[],[])
            if len(image)>65536:
                raise ValueError()
            answer["png"]=base64.b64encode(image).decode()
        elif op=="stop":
            if app and app.poll() is None:
                app.terminate()
                app.wait(timeout=5)
            with record.open("rb") as stream:
                answer["state"]=stream.read(8193).decode()
        else:
            raise ValueError()
        if (wm and wm.poll() is not None) or display.poll() is not None:
            raise RuntimeError()
        subprocess.run(["xdpyinfo"],stdout=subprocess.DEVNULL,check=True,timeout=3)
        answer["elapsedMs"]=round((time.monotonic()-started)*1000)
        print(json.dumps(answer),flush=True)
        if op=="stop":
            return


if __name__=="__main__":
    main()
