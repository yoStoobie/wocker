import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import controller


def test_library(paths,source,package,port,incremental):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]*",package):
        return dict(error="invalid_package")
    allowed=("SYSTEMROOT","WINDIR","SYSTEMDRIVE","COMSPEC","PATHEXT","PATH","PROGRAMFILES",
             "PROGRAMFILES(X86)","PROGRAMW6432","INCLUDE","LIB","LIBPATH","CARGO_HOME")
    env={k:os.environ[k] for k in allowed if k in os.environ}
    env.update(RUSTC=str(paths["rustc"]),CARGO_NET_OFFLINE="true")
    if "sccache" in paths:
        if not port or not 1<=port<=65535:
            return dict(error="invalid_cache_port")
        env.update(RUSTC_WRAPPER=str(paths["sccache"]),SCCACHE_SERVER_PORT=str(port))
        if incremental:
            env["SCCACHE_ALLOW_INCREMENTAL"]="cache"
    elif port or incremental:
        return dict(error="cache_not_admitted")
    with tempfile.TemporaryDirectory() as d:
        env.update(HOME=d,USERPROFILE=d,TEMP=d,TMP=d,TMPDIR=d)
        if os.name=="nt" and "sccache" in paths:
            for key,folder in (("APPDATA","Roaming"),("LOCALAPPDATA","Local")):
                directory=Path(d)/"AppData"/folder
                directory.mkdir(parents=True)
                env[key]=str(directory)
            env.update(SCCACHE_CONF=str(Path(d)/"config"),SCCACHE_CACHED_CONF=str(Path(d)/"cached-config"))
        cmd=[paths["cargo"],"test","--frozen","--lib","--package",package,
             "--target-dir",str(Path(d)/"target"),"-j","1","--","--test-threads=1"]
        start=time.monotonic()
        result=subprocess.run(cmd,cwd=source,env=env,stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=sys.stderr)
        elapsed=round((time.monotonic()-start)*1000)
    cases=re.findall(rb"^test (.+?) \.\.\. ok\r?$",result.stdout,re.M)
    summary=re.findall(rb"^test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;",result.stdout,re.M)
    if result.returncode or not cases or summary!=[str(len(cases)).encode()]:
        return dict(error="test_failure",code=result.returncode,elapsedMs=elapsed)
    return dict(cases=sorted(c.decode() for c in cases),elapsedMs=elapsed,cache="sccache" in paths)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("config",type=Path)
    parser.add_argument("actor")
    parser.add_argument("key")
    parser.add_argument("source",type=Path)
    parser.add_argument("package")
    parser.add_argument("--cache-port",type=int)
    parser.add_argument("--cache-incremental",action="store_true")
    args=parser.parse_args()
    host=json.loads(args.config.read_text())
    owner=host["actors"].get(args.actor)
    tools=host["buildTools"]["owners"].get(owner,{})
    if not {"cargo","rustc","rust-std"}<=tools.keys() or not host["controller"].get("workers"):
        return 1
    packet=dict(op="work.build-preflight",key=args.key,tools=tools)
    def run(paths):
        return test_library(paths,args.source,args.package,args.cache_port,args.cache_incremental)
    report=controller.build_job(args.config,args.actor,packet,run)
    print(json.dumps(report),flush=True)
    return 0 if report.get("output",{}).get("cases") else 1


if __name__=="__main__":
    sys.exit(main())
