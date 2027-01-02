import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import permutations
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parent))
import controller
import rust_snapshot


def command(profile,pins,cache,uncached=False,tree=None,candidate=None):
    workspace=profile["workspace"]
    if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,63}",workspace):
        raise ValueError("workspace")
    def quote(text):
        return "'"+text.replace("'","''")+"'"
    setup=["$ErrorActionPreference='Stop'",f"$env:RUSTUP_TOOLCHAIN={quote(profile['toolchain'])}"]
    for tool in ("rustc","cargo"):
        setup.append(f"if((Get-FileHash (rustup which {tool})).Hash -ne {quote(pins[tool]['sha256'])}){{throw '{tool} digest'}}")
    setup.extend(["rustc -V","cargo -V",profile.get("preflight",""),
                  "$env:CARGO_BUILD_JOBS='6'","$env:CARGO_TARGET_DIR=Join-Path $PWD 'target'",
                  'Write-Output "TITAN_WORKSPACE $PWD"'])
    persist=profile.get("outputRoot") and not uncached
    if profile.get("freshTarget") or persist:
        setup.append(rf"""$expected=Join-Path {quote(profile['workspaceRoot'])} '{workspace}\workspace\target'
if(Test-Path $env:CARGO_TARGET_DIR){{
if((Resolve-Path -LiteralPath $env:CARGO_TARGET_DIR).Path -ne $expected -or ((Get-Item -LiteralPath $expected).Attributes -band [IO.FileAttributes]::ReparsePoint)){{throw 'Unexpected target'}}
Rename-Item -LiteralPath $expected -NewName ('target-prior-'+[guid]::NewGuid().ToString('N'))
}}
if(Test-Path $env:CARGO_TARGET_DIR){{throw 'Target already exists'}}""")
    run="""$start=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
Write-Output "TITAN_START $start"
"""+profile["verify"]+"""
if($LASTEXITCODE -ne 0){throw 'verification failed'}
$end=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
Write-Output "TITAN_END $end"
"""
    if uncached:
        return "\n".join(setup+["$env:RUSTC_WRAPPER=$null",run])
    setup.append(rust_snapshot.check(cache,profile["snapshot"]["sha256"]))
    if candidate:
        candidate=rust_snapshot.directory(candidate)
        setup.append(f"""if(Test-Path -LiteralPath '{candidate}'){{throw 'Candidate exists'}}
Copy-Item -LiteralPath $d -Destination '{candidate}' -Recurse -Force""")
    save=""
    if persist:
        if not re.fullmatch("[a-f0-9]{40,64}",tree):
            raise ValueError("source tree")
        root=rust_snapshot.directory(profile["outputRoot"])
        setup.append(rf"""$store='{root}\{workspace}\{pins['rustc']['sha256']}\{tree}'
$debug=Join-Path $env:CARGO_TARGET_DIR 'debug'
if($env:CARGO_TARGET_DIR -ne $expected){{throw 'Unexpected workspace'}}
if(Test-Path -LiteralPath $store){{
if((Get-Item -LiteralPath $store).Attributes -band [IO.FileAttributes]::ReparsePoint){{throw 'Output link'}}
New-Item -ItemType Directory -Path $env:CARGO_TARGET_DIR | Out-Null
[IO.Directory]::Move($store,$debug)
Write-Output 'TITAN_OUTPUTS restored'
}} else {{
New-Item -ItemType Directory -Path (Split-Path $store) -Force | Out-Null
Write-Output 'TITAN_OUTPUTS cold'
}}""")
        save="""
if((Get-Item -LiteralPath $debug).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Output link'}
[IO.Directory]::Move($debug,$store)
Write-Output 'TITAN_OUTPUTS saved'"""
    setup.append(f"""$exe={quote(profile['client'])}
if((Get-FileHash $exe).Hash -ne {quote(pins['sccache']['sha256'])}){{throw 'sccache digest'}}
& $exe --version
$env:SCCACHE_SERVER_PORT='{int(profile['port'])}'
$env:SCCACHE_DIR={quote(candidate or cache)}
$env:SCCACHE_CACHE_SIZE='16G'
$env:SCCACHE_LOCAL_RW_MODE='{"READ_WRITE" if candidate else "READ_ONLY"}'
$env:SCCACHE_ALLOW_INCREMENTAL='cache'
$env:SCCACHE_IDLE_TIMEOUT='7200'
$env:RUSTC_WRAPPER=$exe
& $exe --start-server
if($LASTEXITCODE -ne 0){{throw 'sccache start failed'}}
try {{
{run}
}} finally {{
  & $exe --show-stats
  & $exe --stop-server
}}{save}""")
    return "\n".join(setup)


def prepare(profile,worker,pins,args,candidate=None):
    repo=Path(args.repo).resolve()
    def output(*cmd):
        return subprocess.check_output(cmd,cwd=repo,encoding="utf-8").strip()
    if json.loads(output("lyra.cmd" if sys.platform=="win32" else "lyra","project","current"))["projectId"]!=profile["projectId"]:
        raise ValueError("project")
    def verify_source():
        if output("git","status","--porcelain") or output("git","rev-parse","HEAD^{tree}")!=args.tree:
            raise ValueError("source")
    verify_source()
    if candidate:
        output("git","merge-base","--is-ancestor","HEAD",profile["snapshot"]["trustedRef"])
    cache=None if args.uncached else rust_snapshot.ensure(profile["snapshot"],worker)
    if args.sync:
        return cache
    job=dict(profile["job"],id=args.key,command=command(profile,pins,cache,args.uncached,args.tree,candidate),
             cache=profile["workspace"],workerIds=[worker],shell="powershell",heavy=True,required=True)
    verify_source()
    return job


def dispatch(profile,worker,pins,args):
    candidate=None
    try:
        snapshot=rust_snapshot.current(profile["snapshot"])
        profile=dict(profile,snapshot=snapshot)
        if ("index" in snapshot and not args.sync and not args.uncached and
            snapshot["destinations"][worker]==snapshot["publisher"] and snapshot.get("tree")!=args.tree):
            candidate=rust_snapshot.directory(snapshot["directory"])+"-"+uuid.uuid4().hex
        job=prepare(profile,worker,pins,args,candidate)
    except (ValueError,OSError,subprocess.SubprocessError):
        return dict(error="preparation_failed",exit=1)
    if args.sync:
        return dict(cache=job,exit=0)
    repo=Path(args.repo).resolve()
    cli=["node",profile["qaCli"]]
    def qa(*cmd):
        return json.loads(subprocess.check_output([*cli,*cmd],cwd=repo,encoding="utf-8"))
    with tempfile.TemporaryDirectory() as d:
        file=Path(d)/"jobs.json"
        file.write_text(json.dumps([job]),encoding="utf-8")
        reply=qa("submit","--ticket",args.ticket,"--repo",".","--base",args.base,"--jobs",str(file))
    request=reply["id"]
    print(request,flush=True)
    while True:
        result=subprocess.run([*cli,"wait",request],cwd=repo,stdout=subprocess.PIPE)
        state=qa("status",request)
        if state["phase"]!="active" or result.returncode==0:
            passed=state.get("outcome")=="passed" and state["snapshot"]["gitTree"]==args.tree
            report=dict(request=request,exit=0 if passed else 1)
            if passed and candidate:
                review=state.get("review") or {}
                if (state["phase"]!="complete" or state.get("reviewed") is not True or
                    review.get("approved") is not True or review.get("verificationGaps")):
                    return dict(request=request,exit=1,error="cache review required")
                attempt=state["jobs"][0]["attempts"][-1]
                if attempt["workerId"]!=worker or attempt["result"]["outcome"]!="passed":
                    return dict(request=request,exit=1,error="publisher mismatch")
                try:
                    report["published"]=rust_snapshot.promote(snapshot,candidate,args.tree,request)
                except (ValueError,OSError,subprocess.SubprocessError):
                    report.update(exit=1,error="publication failed")
            return report
        time.sleep(30)


def warm(profile,name,pins,tree):
    snapshot=profile["snapshot"]
    path=rust_snapshot.directory("\\".join([profile["outputRoot"],profile["workspace"],pins["rustc"]["sha256"],tree,"deps"]))
    remote=rust_snapshot.endpoint(snapshot["destinations"][name])
    return subprocess.check_output(["ssh","-F",snapshot["sshConfig"],"-o","BatchMode=yes",
        "-o","StrictHostKeyChecking=yes",remote,f"Test-Path -LiteralPath '{path}' -PathType Container"],
        text=True,timeout=15).strip()=="True"


def eligible(row,req):
    c=row["capabilities"]
    return (row["admitted"] and row["approved"] and not row["probeDrift"] and
        time.time()*1000-row["lastSeen"]<90000 and not c.get("legacyBusy") and not c.get("lowDisk") and
        all(c[k]==req[k] for k in ("os","arch")) and (not req.get("desktop") or c.get("desktop")) and
        c["memoryMiB"]>=req.get("memoryMiB",0) and
        all(set(req.get(k,[]))<=set(c.get(k,[])) for k in ("cpuFeatures","networks")) and
        all(k in c["tools"] and (not v or c["tools"][k]==v) for k,v in req.get("tools",{}).items()))


def schedule(profile,workers,tasks,tools):
    limits=json.loads(subprocess.check_output(["node",profile["qaCli"],"metrics"],text=True))["hostLimits"]
    rows=json.loads(subprocess.check_output(["node",profile["qaCli"],"workers"],text=True))
    hosts={row["id"]:row["hostId"] for row in rows}
    free={host:limits.get(host,1) for host in hosts.values()}
    for row in rows:
        if row.get("activeAttemptId"):
            free[row["hostId"]]-=1
    choices={}
    for row in rows:
        name=row["id"]
        if name not in profile["estimates"] or name not in workers or not eligible(row,profile["job"]["requirements"]):
            continue
        if limits.get(row["hostId"],1)<1 or (len(tasks)>1 and row.get("activeAttemptId")):
            continue
        if not row.get("activeAttemptId") and free[row["hostId"]]<1:
            continue
        packet=dict(op="work.build-preflight",key=tasks[0].key,tools=tools,requires=[name])
        if controller.request(None,tasks[0].config,tasks[0].actor,packet).get("state")!="ready":
            continue
        cost=profile["estimates"][name]
        try:
            choices[name]=[(cost["warm"] if warm(profile,name,workers[name]["pins"],task.tree) else cost["cold"])
                           +(cost["busy"] if row.get("activeAttemptId") else 0) for task in tasks]
        except (OSError,subprocess.SubprocessError):
            continue
    def score(names):
        seconds=[choices[name][i] for i,name in enumerate(names)]
        return max(seconds),sum(seconds),names
    assignments=permutations(choices,len(tasks))
    if len(tasks)==2:
        assignments=((a,b) for a,b in assignments if hosts[a]!=hosts[b] or free[hosts[a]]>=2)
    result=min(assignments,key=score,default=None)
    if result:
        print(json.dumps(dict(estimatedSeconds=choices,assignment=result)),flush=True)
    return result


def execute(args,profile,workers,tools):
    if [name for name,w in workers.items() if args.worker in w["capabilities"]]!=[args.worker]:
        raise ValueError("worker capability")
    packet=dict(op="work.build-preflight",key=args.key,tools=tools,requires=[args.worker])
    def admitted(paths):
        return dispatch(profile,args.worker,workers[args.worker]["pins"],args)
    report=controller.build_job(args.config,args.actor,packet,admitted)
    print(json.dumps(report),flush=True)
    return report.get("output",{}).get("exit",1)


def main():
    parser=argparse.ArgumentParser()
    for field in ("config","actor","worker","key","repo","ticket","tree","base"):
        parser.add_argument(field)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--uncached",action="store_true")
    mode.add_argument("--sync",action="store_true")
    mode.add_argument("--alongside",nargs=5,metavar=("KEY","REPO","TICKET","TREE","BASE"))
    parser.add_argument("--wait-seconds",type=int,default=0)
    args=parser.parse_args()
    host=json.loads(Path(args.config).read_text(encoding="utf-8"))
    owner=host["actors"][args.actor]
    profile=host["windowsRust"][owner]
    tools=host["buildTools"]["owners"][owner]
    if not {"cargo","rustc","rust-std","sccache"}<=tools.keys() or tools["rustc"]!=profile["toolchain"]:
        raise ValueError("tool policy")
    workers=host["controller"]["workers"]
    if args.worker!="auto":
        if args.alongside:
            parser.error("--alongside requires auto")
        return execute(args,profile,workers,tools)
    if args.sync or args.uncached:
        parser.error("select a worker for sync or control")
    tasks=[args]
    if args.alongside:
        other=argparse.Namespace(**vars(args))
        other.key,other.repo,other.ticket,other.tree,other.base=args.alongside
        if args.key==other.key or host["slots"]<2:
            parser.error("two keys and slots required")
        tasks.append(other)
    for task in tasks:
        if not re.fullmatch("[a-f0-9]{40,64}",task.tree):
            parser.error("source tree")
    deadline=time.monotonic()+args.wait_seconds
    print(json.dumps(dict(schedulingStarted=int(time.time()*1000))),flush=True)
    assignment=schedule(profile,workers,tasks,tools)
    while not assignment and time.monotonic()<deadline:
        time.sleep(min(20,max(0,deadline-time.monotonic())))
        assignment=schedule(profile,workers,tasks,tools)
    if not assignment:
        print(json.dumps(dict(state="blocked",reason="insufficient eligible workers")))
        return 1
    with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
        futures=[]
        for task,name in zip(tasks,assignment):
            task.worker=name
            futures.append(pool.submit(execute,task,profile,workers,tools))
        return max(f.result() for f in futures)


if __name__=="__main__":
    sys.exit(main())
