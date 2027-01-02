import json
from pathlib import Path
import platform
import re
import time

import build_tools
import scratch


def now():
    return time.time_ns()//1000000


def valid(plan):
    needs=plan.get("requires",[])
    return (isinstance(needs,list) and all(isinstance(x,str) and re.fullmatch("[a-z0-9_-]{1,48}",x) for x in needs)
            and all(type(plan.get(k,1)) is int and plan.get(k,1)>0 for k in ("memoryMiB","diskMiB"))
            and ("tools" not in plan or isinstance(plan["tools"],dict) and bool(plan["tools"])))


def busy(db):
    return {r[0] for r in db.execute("SELECT worker FROM jobs WHERE state IN ('admitting','running','cleanup','cancelling','uncertain') "
                                    "UNION SELECT worker FROM build_claims WHERE state='uncertain'")}


def available(worker):
    if worker.get("validUntilMs",2**63)<=now():
        return "stale"
    if worker.get("busy"):
        return "busy"


def select(host,owner,plan,taken,items=(),only=None,dispatch=False,fail_fast=False):
    statuses={}
    diagnostics={}
    policy=host.get("buildTools",{})
    for name,worker in host["controller"]["workers"].items():
        if only and name!=only or owner not in worker.get("owners",[owner]):
            continue
        profile=host["profiles"][worker["profile"]]
        caps=set(worker["capabilities"])
        if (profile["mode"]!="batch" or profile.get("gpu") or caps.intersection({"gpu","desktop","windows","linux"}) or
            not set(plan.get("requires",[]))<=caps|{platform.system().lower()}):
            statuses[name]="unsupported"
            continue
        if (profile["floor"]<plan.get("memoryMiB",1) or profile["disk"]<plan.get("diskMiB",1)
            or profile["floor"]>host["ram"] or profile["disk"]>host["disk"] or profile["cpu"]>host["cpu"]
            or not scratch.fits(host,profile,items,plan)):
            statuses[name]="resources"
            continue
        if available(worker)=="stale":
            statuses[name]="stale"
            continue
        if dispatch and (available(worker)=="busy" or name in taken or len(taken)>=host["slots"]):
            statuses[name]="busy"
            continue
        paths={}
        report={}
        if "tools" in plan:
            packet=dict(op="work.build-preflight",key="match",tools=plan["tools"])
            report,paths=build_tools.inspect(dict(policy,pins=worker.get("pins",{})),owner,packet,fail_fast=fail_fast,
                                             matching=only is None and plan.get("op") not in ("work.build-preflight","work.job","work.job-preflight"))
            if "error" in report:
                return report,{}
            if report["state"]!="ready":
                diagnostics[name]=report["tools"]
                statuses[name]=next(x["status"] for x in report["tools"] if x["status"]!="ready")
                continue
        status=available(worker) or ("busy" if name in taken or len(taken)>=host["slots"] else "ready")
        statuses[name]=status
        if status=="ready":
            return dict(report,state="ready",worker=name,workers=statuses),paths
    reason=next((s for s in ("busy","stale","missing","incompatible","broken","unverified","resources") if s in statuses.values()),"unsupported")
    return dict(state="blocked",reason=reason,workers=statuses,diagnostics=diagnostics),{}


def build(config,host,actor,owner,packet,run,ledger,identity=None):
    if set(packet)-{"op","key","tools","requires","memoryMiB","diskMiB"} or not valid(packet) or "tools" not in packet:
        return {"error":"invalid"}
    spec=json.dumps([packet,identity] if identity else packet,sort_keys=True)
    def duplicate(db):
        prior=db.execute("SELECT * FROM build_claims WHERE owner=? AND key=?",(owner,packet["key"])).fetchone()
        if prior:
            if prior["actor"]!=actor or prior["spec"]!=spec:
                return {"error":"conflict"}
            return dict(state=prior["state"],worker=prior["worker"],duplicate=True)
    with ledger(host) as db:
        if run and (prev:=duplicate(db)):
            return prev
        taken=busy(db)
    report,paths=select(host,owner,packet,taken,fail_fast=bool(run) and not identity)
    if not run or report.get("state")!="ready":
        return report
    worker=report["worker"]
    with ledger(host) as db:
        if prev:=duplicate(db):
            return prev
        taken=busy(db)
        if worker in taken or len(taken)>=host["slots"] or db.execute("SELECT 1 FROM jobs WHERE state='queued'").fetchone():
            return dict(state="blocked",reason="busy")
        if json.loads(Path(config).read_text())!=host or now()>=host.get("expires",{}).get(actor,2**63) or available(host["controller"]["workers"][worker]):
            return dict(state="blocked",reason="stale")
        db.execute("INSERT INTO build_claims VALUES(?,?,?,?,?,'uncertain')",(owner,actor,packet["key"],spec,worker))
    report["output"]=run(paths,host["controller"]["workers"][worker]["pins"]) if identity else run(paths)
    state="completed"
    if identity:
        state=report["state"]=report["output"]["state"]
        report["reason"]=report["output"].get("reason")
    with ledger(host) as db:
        if state=="blocked":
            db.execute("DELETE FROM build_claims WHERE owner=? AND key=?",(owner,packet["key"]))
        else:
            db.execute("UPDATE build_claims SET state=? WHERE owner=? AND key=?",(state,owner,packet["key"]))
    return report
