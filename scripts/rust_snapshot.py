import json
import re
import subprocess
import uuid
from pathlib import Path, PureWindowsPath


def endpoint(value):
    if not re.fullmatch(r"(?:[a-zA-Z0-9_][\w.-]*@)?[a-zA-Z0-9][\w.-]*",value):
        raise ValueError("SSH endpoint")
    return value


def directory(value):
    if not re.fullmatch(r"[A-Za-z]:\\(?:[a-zA-Z0-9_-]+\\)+[a-zA-Z0-9_-]+",value):
        raise ValueError("cache directory")
    return value


def manifest(path):
    return rf"""$ErrorActionPreference='Stop'
$d='{directory(path)}'
if((Get-Item -LiteralPath $d).Attributes -band [IO.FileAttributes]::ReparsePoint){{throw 'cache link'}}
$all=Get-ChildItem -LiteralPath $d -Force -Recurse
if($all | Where-Object {{$_.Attributes -band [IO.FileAttributes]::ReparsePoint}}){{throw 'cache link'}}
$files=$all | Where-Object {{!$_.PSIsContainer}} | Sort-Object FullName
if(!$files -or ($files | Measure-Object Length -Sum).Sum -gt 16GB){{throw 'cache size'}}
$lines=foreach($f in $files){{
$n=$f.FullName.Substring($d.Length+1)
if($n -notmatch '^(preprocessor\\)?(CACHEDIR\.TAG|([a-f0-9]\\){{2,3}}[a-f0-9]{{32,128}})$'){{throw 'unexpected cache entry'}}
$n+' '+(Get-FileHash -LiteralPath $f.FullName).Hash
}}
$bytes=[Text.Encoding]::UTF8.GetBytes(($lines -join '|'))
$manifest=[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($bytes)).Replace('-','')
"""


def check(path,digest):
    if not re.fullmatch("[A-Fa-f0-9]{64}",digest):
        raise ValueError("snapshot digest")
    return manifest(path)+f"""if($manifest -ne '{digest}'){{throw 'cache manifest mismatch'}}
Write-Output $manifest
"""


def current(snapshot):
    if "index" not in snapshot or not Path(snapshot["index"]).exists():
        return snapshot
    record=json.loads(Path(snapshot["index"]).read_text())
    if record["publisher"]!=snapshot["publisher"] or record["seed"]!=snapshot["sha256"]:
        raise ValueError("snapshot scope")
    return dict(snapshot,source=directory(record["source"]),sha256=record["sha256"],tree=record["tree"],seed=record["seed"])


def promote(snapshot,candidate,tree,request):
    digest=subprocess.check_output(["ssh","-F",snapshot["sshConfig"],"-o","BatchMode=yes",
        "-o","StrictHostKeyChecking=yes",endpoint(snapshot["publisher"]),manifest(candidate)+"Write-Output $manifest"],
        text=True,timeout=300).strip()
    if not re.fullmatch("[A-F0-9]{64}",digest):
        raise ValueError("publisher digest")
    path=Path(snapshot["index"])
    record=dict(seed=snapshot.get("seed",snapshot["sha256"]),publisher=snapshot["publisher"],
                source=candidate,sha256=digest,tree=tree,request=request)
    temp=path.with_suffix("."+uuid.uuid4().hex)
    temp.write_text(json.dumps(record))
    temp.replace(path)
    return digest


def ensure(snapshot,worker):
    digest=snapshot["sha256"].upper()
    root=directory(snapshot["directory"])
    source=endpoint(snapshot["publisher"])
    target=endpoint(snapshot["destinations"][worker])
    source_dir=directory(snapshot["source"])
    dest=root+"-"+digest[:16]
    options=["-F",snapshot["sshConfig"],"-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=10"]
    def remote(host,script):
        return subprocess.check_output(["ssh",*options,host,script],text=True,timeout=300).strip()
    if target==source:
        dest=source_dir
    verify=check(dest,digest)
    if remote(target,f"Test-Path -LiteralPath '{dest}'")=="True":
        if remote(target,verify)!=digest:
            raise ValueError("receiver digest")
        return dest
    if remote(source,check(source_dir,digest))!=digest:
        raise ValueError("publisher digest")
    stage=dest+"-"+uuid.uuid4().hex
    subprocess.run(["scp","-3","-r",*options,source+":"+source_dir.replace("\\","/"),
                    target+":"+stage.replace("\\","/")],check=True,timeout=1800)
    publish=check(stage,digest)+f"Rename-Item -LiteralPath '{stage}' -NewName '{PureWindowsPath(dest).name}'"
    if remote(target,publish)!=digest:
        raise ValueError("receiver digest")
    return dest
