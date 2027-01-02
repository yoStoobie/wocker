from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path("scripts").resolve()))
import rust_snapshot
import windows_rust

digest="A"*64
snapshot=dict(directory=r"C:\cache\example",publisher="writer",source=r"C:\cache\seed",
              sha256=digest,sshConfig="private",destinations=dict(a="writer",b="reader"))
with patch("subprocess.check_output",side_effect=["False",digest,digest]) as ssh,patch("subprocess.run") as scp:
    dest=rust_snapshot.ensure(snapshot,"b")
    assert dest.endswith(digest[:16]) and scp.call_count==1
    assert "StrictHostKeyChecking=yes" in scp.call_args.args[0]
    assert "Rename-Item" in ssh.call_args.args[0][-1]
with patch("subprocess.check_output",side_effect=["True",digest]),patch("subprocess.run") as scp:
    assert rust_snapshot.ensure(snapshot,"b")==dest and not scp.called
for responses in (["True","wrong"],["False","wrong"]):
    with patch("subprocess.check_output",side_effect=responses),patch("subprocess.run") as scp:
        try:
            rust_snapshot.ensure(snapshot,"b")
            raise AssertionError("Accepted wrong digest")
        except ValueError:
            assert not scp.called
for fn,value in ((rust_snapshot.endpoint,"-oProxyCommand"),(rust_snapshot.directory,r"C:\x\..\y")):
    try:
        fn(value)
        raise AssertionError("Accepted unsafe argument")
    except ValueError:
        pass
profile=dict(workspace="example",projectId="project",toolchain="1.96.0",port=41000,
             client=r"C:\tools\sccache.exe",verify="cargo test --locked",snapshot=snapshot,job={})
args=SimpleNamespace(repo=".",tree="tree",key="request",uncached=False,sync=False)
pins=dict.fromkeys(["rustc","cargo","sccache"],dict(sha256=digest))
with patch("subprocess.check_output",side_effect=['{"projectId":"project"}',"","tree","","tree"]),patch.object(rust_snapshot,"ensure",return_value=dest):
    job=windows_rust.prepare(profile,"b",pins,args)
    assert job["cache"]=="example" and job["workerIds"]==["b"] and job["heavy"]
    assert "READ_ONLY" in job["command"] and job["command"].index("manifest mismatch")<job["command"].index("--start-server")
    assert "--stop-server" in job["command"] and "Rename-Item" not in job["command"]
with patch("subprocess.check_output",return_value='{"projectId":"other"}'),patch.object(rust_snapshot,"ensure") as transfer:
    assert windows_rust.dispatch(profile,"b",pins,args)["exit"]==1 and not transfer.called
assert "--start-server" not in windows_rust.command(profile,pins,None,True)
profile.update(workspaceRoot=r"C:\ws",outputRoot=r"C:\private\outputs",qaCli="cli")
args.tree="1"*40
args.ticket="TEST-1"
args.base="base"
candidate=r"C:\cache\candidate"
script=windows_rust.command(profile,pins,dest,False,args.tree,candidate)
assert "READ_WRITE" in script and "Copy-Item" in script and "TITAN_OUTPUTS restored" in script
assert script.index("TITAN_END")<script.index("TITAN_OUTPUTS saved") and args.tree in script
with tempfile.TemporaryDirectory() as tmp:
    snapshot.update(index=str(Path(tmp)/"current.json"),trustedRef="origin/dev")
    assert rust_snapshot.current(snapshot)==snapshot
    attempt=dict(workerId="a",result=dict(outcome="passed"))
    accepted=dict(phase="complete",outcome="passed",snapshot=dict(gitTree=args.tree),
                  reviewed=True,review=dict(approved=True),jobs=[dict(attempts=[attempt])])
    for changes in (dict(outcome="failed"),dict(snapshot=dict(gitTree="2"*40)),
                    dict(reviewed=False,review=None),dict(review=dict(approved=False)),
                    dict(review=dict(approved=True,verificationGaps=["missing cases"])),{}):
        result=dict(accepted,**changes)
        with patch.object(windows_rust,"prepare",return_value={}),patch.object(rust_snapshot,"promote") as publish,patch("subprocess.run",return_value=SimpleNamespace(returncode=0)),patch("subprocess.check_output",side_effect=['{"id":"r"}',windows_rust.json.dumps(result)]):
            report=windows_rust.dispatch(profile,"a",pins,args)
            assert report["exit"]==int(bool(changes)) and publish.call_count==int(not changes)
    with patch("subprocess.check_output",return_value="B"*64):
        rust_snapshot.promote(snapshot,candidate,args.tree,"request")
    active=rust_snapshot.current(snapshot)
    assert active["sha256"]=="B"*64 and active["source"]==candidate
    with patch("subprocess.check_output",return_value="invalid"):
        try:
            rust_snapshot.promote(active,candidate,args.tree,"other")
            raise AssertionError("Accepted bad manifest")
        except ValueError:
            assert rust_snapshot.current(snapshot)==active
    with patch.object(windows_rust,"prepare",return_value=dest) as prep:
        args.sync=True
        assert windows_rust.dispatch(profile,"b",pins,args)["exit"]==0 and prep.call_args.args[-1] is None
profile["job"]["requirements"]=dict(os="windows",arch="x64",desktop=True)
profile["estimates"]={name:dict(warm=60,cold=200,busy=300) for name in ("a","b")}
workers={name:dict(pins=pins) for name in profile["estimates"]}
tasks=[SimpleNamespace(tree=name,key=name,config="cfg",actor="owner") for name in workers]
rows=[dict(id=name,hostId=name,admitted=True,approved=True,probeDrift=False,lastSeen=windows_rust.time.time()*1000,
    capabilities=dict(os="windows",arch="x64",memoryMiB=10000,desktop=True)) for name in reversed(workers)]
limits={"a":1,"b":1}
def fleet(cmd,**kw):
    return windows_rust.json.dumps(rows if cmd[-1]=="workers" else dict(hostLimits=limits))
with patch("subprocess.check_output",side_effect=fleet),patch.object(windows_rust.controller,"request",return_value={"state":"ready"}),patch.object(windows_rust,"warm",side_effect=lambda p,n,pins,t:n==t):
    assert windows_rust.schedule(profile,workers,tasks,{})==("a","b")
    rows[0]["capabilities"]["os"]="linux"
    assert windows_rust.schedule(profile,workers,tasks,{}) is None
    rows[0]["capabilities"]["os"]="windows"
    limits["a"]=0
    assert windows_rust.schedule(profile,workers,tasks,{}) is None
    limits["a"]=1
    rows[0]["hostId"]="a"
    assert windows_rust.schedule(profile,workers,tasks,{}) is None
    limits["a"]=2
    assert windows_rust.schedule(profile,workers,tasks,{})==("a","b")
    rows[0]["hostId"]="b"
    rows[1]["activeAttemptId"]="other"
    assert windows_rust.schedule(profile,workers,tasks[:1],{})==("b",)
    assert windows_rust.schedule(profile,workers,tasks,{}) is None
    rows[0]["probeDrift"]=True
    assert windows_rust.schedule(profile,workers,tasks[:1],{})==("a",)
    rows[1]["lastSeen"]=0
    assert windows_rust.schedule(profile,workers,tasks[:1],{}) is None
print("PASS snapshot integrity, reuse, scheduling, busy fallback, admission and stale worker exclusion")
