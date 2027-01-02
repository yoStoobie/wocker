import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time


def sweep(binary, config):
    host = json.loads(Path(config).read_text())
    db = sqlite3.connect(Path(host["db"]).as_uri()+"?mode=ro", uri=True)
    rows = db.execute("SELECT record FROM desktops WHERE state IN ('queued','ready','grace','pending') ORDER BY ticket").fetchall()
    db.close()
    failed = False
    for row, in rows:
        lease = json.loads(row)
        if host["actors"].get(lease["controller"]) != lease["owner"]:
            failed = True
            continue
        now = time.time()*1000
        if lease["state"] == "pending" and now-lease["started"] <= 3600000:
            continue
        if now >= lease["expires"] or lease["state"] == "pending":
            op = "expire"
        elif lease["state"] == "queued":
            op = "poll"
        else:
            continue
        request=dict(op=op,key=lease["key"])
        if lease.get("binding"):
            request.update(space=lease["binding"]["id"],generation=lease["ticket"])
        process = subprocess.run([binary, config, lease["controller"]], text=True, capture_output=True,
                                 input=json.dumps(request), timeout=2400)
        if process.returncode:
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(sweep(*sys.argv[1:]))
