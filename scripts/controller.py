from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing, contextmanager, suppress
import json
import platform
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parent))
import build_tools
import observation
import full_job
import preflight
import reliability
import routing

active=("admitting","running","cleanup","cancelling")
failures=(KeyError,TypeError,ValueError,OSError,sqlite3.Error,subprocess.SubprocessError)


def now():
    return time.time_ns()//1000000


@contextmanager
def ledger(host,read=False):
    db=sqlite3.connect(host["controller"]["db"],timeout=10)
    try:
        db.row_factory=sqlite3.Row
        db.execute("BEGIN" if read else "BEGIN IMMEDIATE")
        version=db.execute("PRAGMA user_version").fetchone()[0]
        if read and version<2:
            db.rollback()
            db.execute("BEGIN IMMEDIATE")
            version=db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0,1,2):
            raise ValueError()
        for n in range(version+1,3):
            script=Path(__file__).resolve().parents[1]/"migrations/controller"/f"{n:04}.sql"
            for statement in script.read_text().split(";"):
                if statement.strip():
                    db.execute(statement)
        yield db
        db.commit()
    finally:
        db.close()


def cases(digest):
    return json.loads(digest) if digest.startswith("[") else [digest]


def permitted(host,actor,owner,digest):
    return (owner and host["actors"].get(actor)==owner and
            now()<host.get("expires",{}).get(actor,2**63) and
            all(item in host["allowed"].get(owner,[]) for item in cases(digest)))


channel=threading.local()


class Broker:
    process=None

    def close(self):
        p=self.process
        if p is None:
            return
        self.process=None
        with suppress(OSError):
            p.stdin.close()
        try:
            p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdout.close()

    def call(self,command,data,timeout):
        if self.process is None or command!=self.command or self.process.poll() is not None:
            self.close()
            self.command=command
            self.process=subprocess.Popen([*command,"--stream"],stdin=subprocess.PIPE,
                                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        p=self.process
        timer=threading.Timer(timeout,p.kill)
        timer.start()
        try:
            if p.stdin.write(data)!=len(data):
                raise ValueError()
            p.stdin.flush()
            raw=p.stdout.readline(262145)
            if len(raw)>262144 or not raw.endswith(b"\n"):
                raise ValueError()
            reply=json.loads(raw)
            if "error" in reply:
                raise ValueError()
            return reply
        except failures:
            self.close()
            raise
        finally:
            timer.cancel()
            timer.join()


def init_channel(channels):
    channel.client=Broker()
    channels.append(channel.client)


def broker(binary,config,row,op,timeout=60,**fields):
    data=json.dumps(dict(op=op,key=row["lease"],**fields))
    if hasattr(channel,"client"):
        return channel.client.call((binary,config,row["actor"]),(data+"\n").encode(),timeout)
    p=subprocess.run([binary,config,row["actor"]],input=data,text=True,capture_output=True,timeout=timeout)
    reply=json.loads(p.stdout)
    if p.returncode or "error" in reply:
        raise ValueError()
    return reply


def view(row):
    return dict(id=row["id"],state=row["state"],worker=row["worker"],
                reason=row["reason"],metrics=json.loads(row["metrics"]))


def build_job(config,actor,packet,run):
    return request(None,config,actor,packet,run)


def request(binary,config,actor,packet,run=None):
    host=json.loads(Path(config).read_text())
    op=packet.get("op")
    if op!="work.observe" and not host.get("controller"):
        return {"error":"disabled"}
    op,key=packet["op"],packet["key"]
    owner=host["actors"].get(actor)
    if not owner or now()>=host.get("expires",{}).get(actor,2**63):
        return {"error":"denied"}
    if not isinstance(key,str) or not re.fullmatch("[a-zA-Z0-9_-]{1,96}",key):
        return {"error":"invalid"}
    if op=="work.observe" and run is None:
        return observation.inspect(host,actor,owner,packet,now())
    if op in ("work.job","work.job-preflight"):
        return full_job.submit(config,host,actor,owner,packet,ledger)
    if op=="work.build-preflight":
        if "workers" in host["controller"]:
            return routing.build(config,host,actor,owner,packet,run,ledger)
        report,paths=build_tools.inspect(host.get("buildTools",{}),owner,packet)
        if run and report.get("state")=="ready":
            report["output"]=run(paths)
        return report
    if run:
        return {"error":"invalid"}
    with ledger(host,read=op in ("work.status","work.result","work.preflight")) as db:
        row=db.execute("SELECT * FROM jobs WHERE owner=? AND key=?",(owner,key)).fetchone()
        if row and row["actor"]!=actor:
            return {"error":"missing"}
        if op in ("work.submit","work.preflight"):
            if "digests" in packet:
                items=packet["digests"]
                if "digest" in packet or not isinstance(items,list) or not 2<=len(items)<=8:
                    return {"error":"invalid"}
                digest=json.dumps(items)
            else:
                digest=packet.get("digest")
                items=[digest]
            needs=packet.get("requires",[])
            if set(packet)-{"op","key","digest","digests","requires","checks","cases","scratchMiB","tools","memoryMiB","diskMiB"} or not routing.valid(packet):
                return {"error":"invalid"}
            if (any(not isinstance(item,str) or not re.fullmatch("[a-f0-9]{64}",item) for item in items)
                or not permitted(host,actor,owner,digest)):
                return {"error":"denied"}
            plan=preflight.plan(host,owner,items,packet)
            if "error" in plan:
                return plan
            needs=sorted(set(needs))
            spec=json.dumps(dict(plan,requires=needs) if plan["checks"] or len(plan)>1 else needs)
            if not row or op=="work.preflight":
                taken=routing.busy(db)
                db.commit()
                match,_=routing.select(host,owner,dict(plan,requires=needs),taken,items)
                db.execute("BEGIN" if op=="work.preflight" else "BEGIN IMMEDIATE")
                row=db.execute("SELECT * FROM jobs WHERE owner=? AND key=?",(owner,key)).fetchone()
                if row and row["actor"]!=actor:
                    return {"error":"missing"}
                if "error" in match:
                    return match
                if match["state"]=="blocked" and (op=="work.preflight" or not row and match["reason"]!="busy"):
                    if match["reason"]=="unsupported":
                        return {"error":"unsupported","state":"incompatible"} if op=="work.preflight" else {"error":"unsupported"}
                    if plan.get("scratchMiB") and match["reason"]=="resources":
                        return {"error":"scratch_insufficient"}
                    return match
            if op=="work.preflight":
                db.commit()
                worker=host["controller"]["workers"][match["worker"]]
                profile=host["profiles"][worker["profile"]]
                builds=items+list(plan["checks"].values())
                if "probe" in plan:
                    builds.append(plan["probe"])
                issue=preflight.verify(host,builds,profile)
                return dict(state="blocked" if issue else "unverified",reason=issue or "requires_isolated_launch",
                            worker=match["worker"],workers=match["workers"],os=platform.system().lower(),capabilities=worker["capabilities"],memoryMiB=profile["floor"],
                            diskMiB=profile["disk"],scratchMiB=plan.get("scratchMiB",0),checks=list(plan["checks"]),inventory="cases" in plan)
            if row:
                if (row["digest"],row["needs"])!=(digest,spec):
                    return {"error":"conflict"}
                return view(row)
            if db.execute("SELECT count(*) FROM jobs WHERE state='queued'").fetchone()[0]>=host["queue"]:
                return {"error":"backpressure"}
            ticket=db.execute("INSERT INTO jobs(owner,actor,key,lease,digest,needs,state,created) VALUES(?,?,?,?,?,?,'queued',?)",
                (owner,actor,key,"internal-"+uuid.uuid4().hex,digest,spec,now())).lastrowid
            return view(db.execute("SELECT * FROM jobs WHERE id=?",(ticket,)).fetchone())
        if not row:
            return {"error":"missing"}
        if op=="work.status":
            return view(row)
        if op=="work.cancel":
            if row["state"] in ("admitting","cancelling"):
                db.execute("UPDATE jobs SET state='cancelling' WHERE id=?",(row["id"],))
                return dict(view(row),state="cancelling")
            if row["state"] not in ("queued","cancelled"):
                return {"error":"too_late"}
            if row["state"]=="queued":
                elapsed=now()-row["created"]
                db.execute("UPDATE jobs SET state='cancelled',metrics=? WHERE id=?",
                           (json.dumps(dict(totalMs=elapsed,queueMs=elapsed)),row["id"]))
            return view(db.execute("SELECT * FROM jobs WHERE id=?",(row["id"],)).fetchone())
        if op!="work.result" or row["state"] not in ("succeeded","failed") or row["reason"] not in (None,"exit","incomplete","assertion","environment","scratch_quota","scratch_denied"):
            return {"error":"unconfirmed"}
    if not permitted(host,actor,owner,row["digest"]):
        return {"error":"denied"}
    if not preflight.authorized(host,row,cases(row["digest"])):
        return {"error":"denied"}
    exported=broker(binary,config,row,"export")
    result=view(row)
    if len(cases(row["digest"]))==1:
        return dict(result,reply=exported["reply"])
    count=result["metrics"]["completed"]
    first=2+result["metrics"].get("probes",0)
    with closing(sqlite3.connect(Path(host["db"]).resolve().as_uri()+"?mode=ro",uri=True)) as evidence:
        records=evidence.execute(
            "SELECT payload FROM evidence JOIN desktops USING(ticket) WHERE ticket=? AND owner=? AND key=? "
            "AND state='released' AND sequence BETWEEN ? AND ? ORDER BY sequence",
            (exported["ticket"],owner,row["lease"],first,first+count-1))
        replies=[json.loads(record[0]) for record in records]
    if len(replies)!=count or replies[-1]!=exported["reply"]:
        return {"error":"unconfirmed"}
    return dict(result,replies=replies)


def update(host,row,state,metrics,reason=None):
    metrics.update(progressAt=now(),heartbeatAt=now(),phase=state)
    if state not in active:
        metrics["totalMs"]=now()-row["created"]
    with ledger(host) as db:
        db.execute("UPDATE jobs SET state=?,metrics=?,reason=? WHERE id=?",
                   (state,json.dumps(metrics),reason,row["id"]))


def reconcile(host):
    with ledger(host,read=True) as db:
        rows=db.execute("SELECT * FROM jobs WHERE state='uncertain'").fetchall()
    for row in rows:
        try:
            if not reliability.released(host,row):
                continue
        except failures:
            continue
        metrics=json.loads(row["metrics"])
        state,reason="failed","interrupted"
        if metrics.pop("exportVerified",False):
            reason=metrics.pop("outcome",None)
            state="failed" if reason else "succeeded"
        metrics.update(reconciled=True,phase=state,totalMs=now()-row["created"])
        with ledger(host) as db:
            db.execute("UPDATE jobs SET state=?,reason=?,metrics=? WHERE id=? AND state='uncertain' AND lease=?",
                       (state,reason,json.dumps(metrics),row["id"],row["lease"]))


def claim(host):
    with ledger(host,read=True) as db:
        rows=db.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY id").fetchall()
        taken=routing.busy(db)
    for row in rows:
        match={"reason":"revoked"}
        if permitted(host,row["actor"],row["owner"],row["digest"]):
            match,_=routing.select(host,row["owner"],preflight.spec(row),taken,cases(row["digest"]),dispatch=True)
        with ledger(host) as db:
            if not db.execute("SELECT 1 FROM jobs WHERE id=? AND state='queued'",(row["id"],)).fetchone():
                continue
            worker=match.get("worker")
            reason=match.get("reason") or match.get("error")
            taken=routing.busy(db)
            if reason=="busy" or worker and (worker in taken or len(taken)>=host["slots"]):
                if row["reason"]!="busy":
                    db.execute("UPDATE jobs SET reason='busy' WHERE id=?",(row["id"],))
                continue
            if not worker:
                db.execute("UPDATE jobs SET state='failed',reason=?,metrics=? WHERE id=?",
                           (reason,json.dumps(dict(totalMs=now()-row["created"])),row["id"]))
                return False
            metrics=json.dumps(dict(progressAt=now(),phase="admitting"))
            db.execute("UPDATE jobs SET state='admitting',worker=?,reason=NULL,metrics=? WHERE id=?",(worker,metrics,row["id"]))
            return db.execute("SELECT * FROM jobs WHERE id=?",(row["id"],)).fetchone()


def execute(binary,config,host,row,metrics,lease):
    phase="preflight"
    try:
        start=now()
        items=cases(row["digest"])
        plan=preflight.spec(row)
        profile=host["profiles"][host["controller"]["workers"][row["worker"]]["profile"]]
        builds=items+list(plan["checks"].values())
        if "probe" in plan:
            builds.append(plan["probe"])
        if "tools" in plan:
            with ThreadPoolExecutor(max_workers=1) as pool:
                integrity=pool.submit(preflight.verify,host,builds,profile)
                match,_=routing.select(host,row["owner"],plan,set(),items,row["worker"])
                reason=integrity.result()
            if not reason and match.get("state")!="ready":
                reason=match.get("reason") or "unverified"
        else:
            reason=preflight.verify(host,builds,profile)
        reply=None
        metrics.update(probes=0)
        probes=[(digest,"") for digest in plan["checks"].values()]
        if "cases" in plan:
            probes.extend((item,"inventory") for item in items)
        for digest,target in probes:
            if reason:
                break
            current=json.loads(Path(config).read_text())
            if not preflight.authorized(current,row,items) or not permitted(current,row["actor"],row["owner"],digest):
                reason="revoked"
                break
            lease=broker(binary,config,row,"run",sequence=lease["sequence"],digest=digest,target=target)
            reply=lease["reply"]
            metrics["probes"]+=1
            update(host,row,"running",metrics)
            if reply["exit"] or (target and not reply.get("verified")):
                reason="inventory_failed" if target else "dependency_failed"
        metrics.update(preflightMs=now()-start,ready=reason is None)
        phase="execution"
        start=now()
        metrics.update(completed=0,processMs=0)
        update(host,row,"running",metrics)
        for index,digest in enumerate(items):
            if reason:
                break
            policy=json.loads(Path(config).read_text())
            if not permitted(policy,row["actor"],row["owner"],row["digest"]) or not preflight.authorized(policy,row,items):
                reason="revoked"
                break
            target=""
            if "cases" in plan:
                target=json.dumps(plan["cases"] if len(items)==1 else plan["cases"][index])
            if "scratchMiB" in plan:
                target=json.dumps(dict(cases=plan["cases"],scratchMiB=plan["scratchMiB"],probe=plan["probe"]))
            lease=broker(binary,config,row,"run",sequence=lease["sequence"],digest=digest,target=target)
            reply=lease["reply"]
            if "scratchMiB" in plan:
                metrics.update(scratchMiB=plan["scratchMiB"],scratchPeakBytes=reply.get("scratchPeakBytes",0),
                               scratchProbeMs=reply.get("scratchProbeMs",0))
                if not reply.get("scratchReady"):
                    metrics["ready"]=False
                    reason="scratch_preflight"
                    break
            metrics["completed"]+=1
            metrics["processMs"]+=reply["elapsedMs"]
            update(host,row,"running",metrics)
            if "peakRssKiB" in reply:
                metrics["peakRssKiB"]=max(metrics.get("peakRssKiB",0),reply["peakRssKiB"])
            if "cpuMs" in reply:
                metrics["cpuMs"]=metrics.get("cpuMs",0)+reply["cpuMs"]
            if target and not reply.get("verified"):
                reason=reply.get("failure","incomplete")
                break
            if reply["exit"]!=0:
                reason="exit"
                break
        metrics["executionMs"]=now()-start
        phase="cleanup"
        update(host,row,phase,metrics)
        start=now()
        if reply is not None and broker(binary,config,row,"export")["reply"]!=reply:
            raise ValueError()
        if reply is not None:
            metrics.update(exportVerified=True,outcome=reason)
            update(host,row,phase,metrics)
        if broker(binary,config,row,"release" if reply is not None else "cancel")["state"]!="released":
            raise ValueError()
        metrics["cleanupMs"]=now()-start
        metrics.pop("exportVerified",None)
        metrics.pop("outcome",None)
        update(host,row,"failed" if reason else "succeeded",metrics,reason)
    except failures:
        update(host,row,"uncertain",metrics,phase)


def admit(binary,config,host,row):
    start=now()
    metrics=dict(queueMs=start-row["created"])
    try:
        current=json.loads(Path(config).read_text())
        worker=host["controller"]["workers"][row["worker"]]
        if current!=host or routing.available(worker) or not permitted(current,row["actor"],row["owner"],row["digest"]):
            update(host,row,"failed",metrics,"stale")
            return
        profile=worker["profile"]
        limit=reliability.Deadline(120,900)
        lease=broker(binary,config,row,"acquire",profile=profile)
        while True:
            current=json.loads(Path(config).read_text())
            allowed=(current.get("controller")==host["controller"] and not routing.available(worker) and
                     current.get("buildTools")==host.get("buildTools") and
                     permitted(current,row["actor"],row["owner"],row["digest"]))
            waiting=lease["state"]=="queued"
            ahead=reliability.ahead(host,lease["ticket"]) if waiting else None
            marker=(lease["state"],lease["sequence"],ahead)
            changed=marker!=limit.last
            stalled=not limit.observe(marker)
            with ledger(host) as db:
                cancelled=db.execute("SELECT state FROM jobs WHERE id=?",(row["id"],)).fetchone()[0]=="cancelling"
                if waiting and (changed or now()-metrics["heartbeatAt"]>=2000):
                    metrics.update(heartbeatAt=now(),phase="waiting")
                    if changed:
                        metrics["progressAt"]=now()
                    db.execute("UPDATE jobs SET metrics=? WHERE id=?",(json.dumps(metrics),row["id"]))
                if allowed and not cancelled and not stalled and lease["state"]=="ready" and lease["sequence"]==1:
                    metrics.update(setupMs=now()-start,reservedMiB=lease["chargeMiB"],brokerQueueMs=lease["queueMs"],progressAt=now(),heartbeatAt=now(),phase="running")
                    db.execute("UPDATE jobs SET state='running',metrics=? WHERE id=?",(json.dumps(metrics),row["id"]))
                    break
            if cancelled or not allowed or stalled:
                if broker(binary,config,row,"cancel")["state"]!="released":
                    raise ValueError()
                if stalled and allowed and not cancelled:
                    update(host,row,"failed",metrics,"admission_stalled")
                else:
                    update(host,row,"cancelled",metrics,"cancel" if cancelled else "revoked")
                return
            if lease["state"]!="queued":
                raise ValueError()
            time.sleep(min(.2,limit.remaining()))
            remaining=limit.hard-time.monotonic()
            if limit.remaining() and remaining>1:
                lease=broker(binary,config,row,"poll",timeout=min(60,remaining))
            elif remaining>0:
                time.sleep(limit.remaining())
        execute(binary,config,host,row,metrics,lease)
    except failures:
        update(host,row,"uncertain",metrics,"admission")


def pump(binary,config,mode="--serve"):
    if mode=="--health":
        host=json.loads(Path(config).read_text())
        with closing(sqlite3.connect(Path(host["controller"]["db"]).resolve().as_uri()+"?mode=ro",uri=True)) as db:
            print(json.dumps(reliability.health(host,db,now())))
        return
    if mode not in ("--serve","--drain"):
        raise ValueError()
    host=json.loads(Path(config).read_text())
    path=host["controller"]["db"]
    lock=sqlite3.connect(path+".lock",timeout=0)
    channels=[]
    try:
        lock.execute("BEGIN EXCLUSIVE")
        with ledger(host) as db:
            db.execute("UPDATE jobs SET state='uncertain',reason='interrupted' WHERE state IN ('admitting','running','cleanup','cancelling')")
        futures=[]
        tick=0
        with ThreadPoolExecutor(max_workers=host["slots"]+1,initializer=init_channel,initargs=(channels,)) as pool:
            while True:
                for f in list(futures):
                    if f.done():
                        f.result()
                        futures.remove(f)
                policy=json.loads(Path(config).read_text())
                if policy.get("controller",{}).get("db")!=path:
                    return
                if time.monotonic()>=tick:
                    reliability.heartbeat(policy).touch()
                    reconcile(policy)
                    tick=time.monotonic()+2
                row=None
                if len(futures)<host["slots"]:
                    pending=pool.submit(claim,policy)
                    while wait([pending],timeout=2).not_done:
                        reliability.heartbeat(policy).touch()
                    row=pending.result()
                if row is False:
                    continue
                if row:
                    futures.append(pool.submit(admit,binary,config,policy,row))
                elif not futures and mode=="--drain":
                    return
                elif futures:
                    wait(futures,timeout=.1,return_when=FIRST_COMPLETED)
                else:
                    time.sleep(.1)
    finally:
        for client in channels:
            client.close()
        if lock.in_transaction:
            reliability.heartbeat(host).unlink(missing_ok=True)
        lock.close()


if __name__=="__main__":
    pump(*sys.argv[1:])
