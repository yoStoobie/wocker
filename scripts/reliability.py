from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import time

import routing


class Deadline:
    def __init__(self,idle,maximum):
        self.idle=idle
        start=time.monotonic()
        self.hard=start+maximum
        self.until=min(self.hard,start+idle)
        self.last=None

    def remaining(self):
        return max(0,self.until-time.monotonic())

    def observe(self,marker):
        current=time.monotonic()
        if current>=self.until:
            return False
        if marker!=self.last:
            self.last=marker
            self.until=min(self.hard,current+self.idle)
        return True


def records(host):
    return sqlite3.connect(Path(host["db"]).resolve().as_uri()+"?mode=ro",uri=True,timeout=1)


def ahead(host,ticket):
    with closing(records(host)) as db:
        return db.execute("SELECT count(*) FROM desktops WHERE state='queued' AND ticket<?",(ticket,)).fetchone()[0]


def released(host,row):
    with closing(records(host)) as db:
        db.execute("BEGIN")
        result=db.execute("SELECT ticket,record FROM desktops WHERE owner=? AND key=? AND state='released'",
                          (row["owner"],row["lease"])).fetchone()
        if not result:
            return False
        ticket,raw=result
        lease=json.loads(raw)
        if (lease["state"]!="released" or lease["ticket"]!=ticket or lease["volume"]!=""
                or lease["node"]!=host["node"] or lease["owner"]!=row["owner"]
                or lease["controller"]!=row["actor"] or lease["key"]!=row["lease"]
                or not re.fullmatch("titan-[a-f0-9]{24}",lease["name"])):
            return False
        root=Path(host["root"])
        if not root.is_absolute() or root.is_symlink() or not root.is_dir():
            return False
        try:
            (root/lease["name"]).lstat()
            return False
        except FileNotFoundError:
            pass
        last=db.execute("SELECT operation FROM transitions WHERE ticket=? AND state='released' ORDER BY id DESC LIMIT 1",
                        (ticket,)).fetchone()
        if not last or (json.loads(row["metrics"]).get("exportVerified") and not lease.get("exported")):
            return False
        if lease["seq"]==0:
            return not lease["allocated"] and last[0] in ("expire","cancel")
        if last[0]!="destroy" or lease["seq"]<2:
            return False
        count=db.execute("SELECT count(*) FROM evidence WHERE ticket=? AND sequence BETWEEN 1 AND ?",
                         (ticket,lease["seq"]-1)).fetchone()[0]
        return count==lease["seq"]-1


def resources(host):
    available={k:host[k] for k in ("slots","cpu","ram","disk")}
    try:
        with closing(records(host)) as db:
            for state,raw in db.execute("SELECT state,record FROM desktops WHERE state!='released'"):
                lease=json.loads(raw)
                if lease["allocated"]:
                    available["disk"]-=lease["spec"]["disk"]
                if state not in ("queued","stopped"):
                    available["slots"]-=1
                    available["cpu"]-=lease["spec"]["cpu"]
                    available["ram"]-=lease["charge"]
    except (sqlite3.Error,OSError,KeyError,ValueError,TypeError):
        return None
    return available


def heartbeat(host):
    return Path(host["controller"]["db"]+".pulse")


def health(host,db,now):
    try:
        age=now-heartbeat(host).stat().st_mtime_ns//1000000
    except FileNotFoundError:
        age=None
    fresh=age is not None and 0<=age<10000
    free=resources(host)
    workers={}
    for name,worker in host["controller"]["workers"].items():
        profile=host["profiles"][worker["profile"]]
        fits=None if free is None else (free["slots"]>0 and free["cpu"]>=profile["cpu"]
            and free["ram"]>=profile["floor"] and free["disk"]>=profile["disk"])
        workers[name]=dict(state=routing.available(worker) or "idle",phase=None,capacityFits=fits,progressAgeMs=None,workerHeartbeatAgeMs=None)
    if db.execute("PRAGMA user_version").fetchone()[0]>=2:
        for name, in db.execute("SELECT worker FROM build_claims WHERE state='uncertain'"):
            if name in workers:
                workers[name].update(state="uncertain",phase="build")
    for name,state,raw in db.execute("SELECT worker,state,metrics FROM jobs WHERE state IN ('admitting','running','cleanup','cancelling','uncertain')"):
        if name in workers:
            metrics=json.loads(raw)
            progress=metrics.get("progressAt")
            beat=metrics.get("heartbeatAt",progress)
            workers[name].update(state=state,phase=metrics.get("phase"),
                                 workerHeartbeatAgeMs=now-beat if beat else None,
                                 progressAgeMs=now-progress if progress else None)
    return dict(heartbeatAgeMs=age,dispatcherLive=fresh,available=free,workers=workers)
