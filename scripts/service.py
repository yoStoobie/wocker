import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import controller
from home import dispatch


def serve(binary,config,actor):
    for line in iter(lambda:sys.stdin.buffer.readline(8193),b""):
        if len(line)>8192 or not line.endswith(b"\n"):
            raise ValueError("invalid frame")
        try:
            request=json.loads(line)
            if actor=="--home":
                reply=dispatch(binary,config,request)
            elif isinstance(request,dict) and str(request.get("op","")).startswith("work."):
                reply=controller.request(binary,config,actor,request)
            else:
                process=subprocess.run([binary,config,actor],input=line,capture_output=True,timeout=90)
                reply=json.loads(process.stdout)
        except controller.failures:
            reply={"error":"unavailable"}
        print(json.dumps(reply),flush=True)


if __name__=="__main__":
    serve(*sys.argv[1:])
