import hashlib
import json
import re


digests=("sourceDigest","profileRevision","toolchainDigest")
limits=("cpu","memoryMiB","diskMiB")
fields={"op","key","worker","os","isolation","deadlineMs",*digests,*limits}
availability_states={"ready","busy","booting","draining","unknown"}


def inspect(host,actor,owner,packet,now):
    observers=host.get("qaObservers",{})
    if not observers:
        return {"error":"disabled"}
    worker=packet.get("worker")
    if (set(packet)!=fields or not isinstance(worker,str) or not re.fullmatch("[a-zA-Z0-9_-]{1,96}",worker)
        or packet["os"] not in ("windows","linux") or packet["isolation"] not in ("machine","process")
        or any(not isinstance(packet[key],str) or not re.fullmatch("[a-f0-9]{64}",packet[key]) for key in digests)
        or any(type(packet[key]) is not int or not 0<packet[key]<2**63 for key in (*limits,"deadlineMs"))):
        return {"error":"invalid"}
    candidate=observers.get(worker)
    if not candidate or candidate.get("owner")!=owner:
        return {"error":"missing"}
    heartbeat=candidate["heartbeatAtMs"]
    availability=candidate["availability"]
    if (candidate["os"] not in ("windows","linux") or candidate["isolation"] not in ("machine","process")
        or availability not in availability_states
        or not re.fullmatch("[a-f0-9]{64}",candidate["imageDigest"])
        or any(not re.fullmatch("[a-f0-9]{64}",candidate[key]) for key in digests[1:])
        or any(type(candidate[key]) is not int or not 0<candidate[key]<2**63
               for key in (*limits,"heartbeatAtMs","validUntilMs"))):
        return {"error":"unavailable"}
    qualification={key:candidate[key] for key in ("os","isolation","imageDigest",*digests[1:])}
    identity=json.dumps([1,actor,owner,qualification,packet],sort_keys=True,separators=(",",":"))
    lease="qa-observe-"+hashlib.sha256(identity.encode()).hexdigest()
    if not heartbeat<=now<candidate["validUntilMs"]:
        availability="stale"
    if packet["deadlineMs"]<=now:
        reason="deadline_expired"
    elif availability!="ready":
        reason=availability
    elif packet["os"]!=candidate["os"] or packet["isolation"]!=candidate["isolation"]:
        reason="target_mismatch"
    elif packet["profileRevision"]!=candidate["profileRevision"]:
        reason="profile_mismatch"
    elif packet["toolchainDigest"]!=candidate["toolchainDigest"]:
        reason="toolchain_mismatch"
    elif any(packet[key]>candidate[key] for key in limits):
        reason="resources"
    else:
        reason="eligible"
    return dict(mode="observe",dispatch=False,leaseKey=lease,worker=worker,heartbeatAtMs=heartbeat,
                os=candidate["os"],isolation=candidate["isolation"],imageDigest=candidate["imageDigest"],
                availability=availability,readiness="eligible" if reason=="eligible" else "blocked",
                reason=reason,logs=[reason],result=None,cleanup="not_started")
