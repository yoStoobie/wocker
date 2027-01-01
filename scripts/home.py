import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import controller


def dispatch(binary, config, envelope):
    if set(envelope) != {"version","project","principal","actor","request"} or envelope["version"] != 1:
        raise ValueError()
    host = json.loads(Path(config).read_text())
    actor = envelope["actor"]
    project = envelope["project"]
    principal = envelope["principal"]
    owner = project + "/" + principal
    if "/" in project or "/" in principal or host["actors"].get(actor) != owner:
        raise ValueError()
    if host.get("expires",{}).get(actor,2**63)<=time.time_ns()//1000000:
        raise ValueError()
    request = envelope["request"]
    if isinstance(request,dict) and str(request.get("op","")).startswith("work."):
        return controller.request(binary,config,actor,request)
    if request == {"op":"workspaces"}:
        db = sqlite3.connect(Path(host["db"]).as_uri()+"?mode=ro", uri=True)
        try:
            rows = db.execute("SELECT d.record FROM workspaces w JOIN desktops d ON w.owner=d.owner AND w.lease_key=d.key WHERE w.owner=? ORDER BY w.volume", (owner,))
            items = []
            for row, in rows:
                lease = json.loads(row)
                items.append({key:lease[key] for key in ("volume","profile","state","ticket","seq","key","expires")})
            return {"items":items}
        finally:
            db.close()
    result = subprocess.run([binary, config, actor], input=json.dumps(request), capture_output=True,
                            text=True, timeout=2400)
    return json.loads(result.stdout)


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(8193)
        if len(raw)>8192:
            raise ValueError()
        response = dispatch(sys.argv[1],sys.argv[2],json.loads(raw))
        print(json.dumps(response))
        sys.exit(int("error" in response))
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error, subprocess.SubprocessError):
        print('{"error":"unavailable"}')
        sys.exit(1)
