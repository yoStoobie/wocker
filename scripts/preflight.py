import hashlib
import json
from pathlib import Path
import re
import time
import scratch


def selection(names,indices):
    return (isinstance(indices,list) and 1<=len(indices)<=100 and
            all(type(i) is int and 0<=i<len(names) for i in indices) and
            len(indices)==len(set(indices)))


def inventory(names,text):
    return sorted(text.splitlines())==sorted(name+": test" for name in names)


def complete(expected,total,text):
    summary=re.findall(r"^test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; (\d+) filtered out;",text,re.M)
    passed=re.findall(r"^test ([\w:]+) \.\.\. ok$",text,re.M)
    return (summary==[(str(len(expected)),str(total-len(expected)))] and
            sorted(passed)==sorted(expected) and len(re.findall(r"^test .* \.\.\. ",text,re.M))==len(expected))


def failure(expected,total,text,code):
    if code!=101:
        return "incomplete"
    if re.search(r"Os \{ code: \d+, kind: (PermissionDenied|StorageFull|NotFound),",text):
        return "environment"
    records=re.findall(r"^test ([\w:]+) \.\.\. (ok|FAILED)$",text,re.M)
    failed=sum(status=="FAILED" for _,status in records)
    summary=(f"test result: FAILED. {len(expected)-failed} passed; {failed} failed; "
             f"0 ignored; 0 measured; {total-len(expected)} filtered out;")
    return "assertion" if failed and sorted(name for name,_ in records)==sorted(expected) and summary in text else "incomplete"


def plan(host,owner,items,packet):
    checks=packet.get("checks",[])
    if (not isinstance(checks,list) or len(checks)>4 or
        any(not isinstance(k,str) or not re.fullmatch("[a-z0-9_-]{1,48}",k) for k in checks)
        or len(set(checks))!=len(checks)):
        return dict(error="invalid")
    probes={}
    for name in checks:
        build=host.get("checks",{}).get(name)
        if not build:
            return dict(error="missing_dependency",check=name)
        if build in host.get("suites",{}) or build not in host["allowed"].get(owner,[]) or not re.fullmatch("[a-f0-9]{64}",build):
            return dict(error="denied")
        probes[name]=build
    suites=host.get("suites",{})
    spec=scratch.contract(host,items,packet)
    if "error" in spec:
        return spec
    spec["checks"]=probes
    for key in ("tools","memoryMiB","diskMiB"):
        if key in packet:
            spec[key]=dict(sorted(packet[key].items())) if key=="tools" else packet[key]
    if any(d in suites for d in items) or "cases" in packet:
        indices=packet.get("cases")
        groups=[indices] if len(items)==1 else indices
        if not isinstance(groups,list) or len(groups)!=len(items):
            return dict(error="invalid_selection")
        catalogs=[]
        for digest,group in zip(items,groups):
            names=suites.get(digest)
            if (not isinstance(names,list) or not 1<=len(names)<=100 or
                any(not re.fullmatch("[A-Za-z0-9_:]{1,160}",s) for s in names) or
                len(set(names))!=len(names) or not selection(names,group)):
                return dict(error="invalid_selection")
            catalogs.append(hashlib.sha256(json.dumps(names).encode()).hexdigest())
        spec.update(cases=indices,catalog=catalogs[0] if len(items)==1 else catalogs)
    return spec


def spec(row):
    data=json.loads(row["needs"])
    return dict(requires=data,checks={}) if isinstance(data,list) else data


def authorized(host,row,items):
    request=spec(row)
    packet=dict(request,checks=list(request["checks"]))
    current=plan(host,row["owner"],items,packet)
    return dict(current,requires=request["requires"])==request and all(
        d in host["allowed"].get(row["owner"],[]) for d in items)


def verify(host,items,profile):
    def check(item):
        path=Path(host["store"])/item
        try:
            if path.is_symlink() or not path.is_file():
                return "missing_build"
            if path.stat().st_size>profile["disk"]*1048576-16384:
                return "disk_limit"
            with path.open("rb") as f:
                if hashlib.file_digest(f,"sha256").hexdigest()!=item:
                    return "digest_mismatch"
        except OSError:
            return "unreadable_build"

    unique=list(dict.fromkeys(items))
    if len(unique)<2:
        return check(unique[0]) if unique else None
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        return next((issue for issue in pool.map(check,unique) if issue),None)


def arguments(names,target):
    if target=="inventory":
        return ["--list","--format","terse"],[]
    indices=json.loads(target)
    if not selection(names,indices):
        raise ValueError()
    expected=[names[i] for i in indices]
    if any(not re.fullmatch("[A-Za-z0-9_:]{1,160}",s) for s in expected):
        raise ValueError()
    return ["--test-threads=1","--exact",*expected],expected


def collect(stream,output,times):
    limit=32768 if times is not None else 8192
    while len(output)<=limit:
        line=stream.readline(limit+1-len(output))
        if not line:
            break
        output.extend(line)
        if times is not None and line.startswith(b"test ") and line.rstrip().endswith(b" ... ok"):
            times.append(time.perf_counter_ns())
    return len(output)>limit
