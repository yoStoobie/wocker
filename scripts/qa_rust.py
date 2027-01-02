import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

import rust_cache as cache

cli=Path.home()/".agent-tools/qa/cli.mjs"


def qa(*args):
    return json.loads(subprocess.check_output(["node",cli,*args],text=True,encoding="utf-8"))


def restore(request,expected,bundle,owner):
    if not re.fullmatch("q-[0-9a-f-]{36}",request) or not re.fullmatch("[0-9a-f]{64}",expected):
        raise ValueError("Invalid producer or digest")
    with tempfile.TemporaryDirectory() as d:
        qa("evidence",request,d)
        receipt=json.loads((Path(d)/"request.json").read_text())
        if receipt["projectId"]!=owner.split("/")[0]:
            raise ValueError("Different QA project")
        job,=[j for j in receipt["jobs"] if j["key"]=="rust-build" and j["outcome"]=="passed"]
        folder=Path(d)/job["attemptId"]
        manifest=json.loads((folder/"qa-output-manifest.json").read_text())
        output=manifest["outputs"]["test"]
        if output["sha256"]!=expected:
            raise ValueError("Unapproved digest")
        with (bundle/expected).open("xb") as f:
            for name in output["chunks"]:
                if not re.fullmatch(r"qa-output-[0-9]{6}\.bin",name):
                    raise ValueError("Invalid chunk")
                f.write((folder/name).read_bytes())
        if cache.digest(bundle/expected)!=expected:
            raise ValueError("Corrupt artifact")
        return manifest["identity"]


def submit(args,bundle):
    settings=json.loads(args.recipe.read_text())
    if (set(settings)!={"source","scope","version","pins","plan"} or
        set(settings["pins"])!={"cargo","rustc"} or
        not {"target","package","image"}<=settings["plan"].keys()<=
            {"target","package","image","test","features","timeoutSeconds"} or
        not re.fullmatch("[a-z0-9_-]{1,64}",settings["scope"])):
        raise ValueError("Invalid QA recipe")
    project=qa_project()
    owner=project+"/"+settings["scope"]
    settings.update(owner=owner,binaries=args.binaries,dependencies=args.dependencies,run=args.run)
    source=Path(settings.pop("source")).resolve()
    if not (source/"Cargo.lock").is_file() or bundle.resolve().is_relative_to(source):
        raise ValueError("Expected a separate, reviewed source directory")
    (bundle/"source").mkdir()
    cache.snapshot(source,bundle/"source")
    if args.reuse:
        settings["identity"]=restore(args.reuse,args.digest,bundle,owner)
        settings["digest"]=args.digest
    (bundle/"job.json").write_text(json.dumps(settings))
    job=dict(id="rust-build",name="Rust test preparation",workerIds=[args.worker],
             command="python scripts/qa_rust_worker.py "+bundle.name,shell="cmd",
             timeoutSeconds=1200,heavy=not args.reuse,required=True,resources=[],
             requirements=dict(os="windows",arch="x64",memoryMiB=4096,cpuFeatures=[],
                               tools=dict(python="",rust=settings["version"],cargo=settings["version"]),
                               networks=[],desktop=False))
    if args.dependencies:
        job["cache"]="rust-"+cache.key(owner)[:32]
    if args.binaries and not args.reuse:
        job["outputManifest"]=dict(path="artifacts/rust-output.json",maxFiles=128,
                                   maxBytes=2**31,maxFileBytes=24*1024*1024)
    with tempfile.TemporaryDirectory() as d:
        jobs=Path(d)/"jobs.json"
        jobs.write_text(json.dumps([job]))
        result=qa("submit","--ticket",args.ticket,"--repo",".","--jobs",jobs)
        print(result["id"])


def qa_project():
    return json.loads(subprocess.check_output(["lyra.cmd","project","current"],text=True))["projectId"]


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("recipe",type=Path)
    parser.add_argument("--ticket",required=True)
    parser.add_argument("--worker",required=True)
    parser.add_argument("--binaries",action="store_true")
    parser.add_argument("--dependencies",action="store_true")
    parser.add_argument("--reuse")
    parser.add_argument("--digest")
    parser.add_argument("--run",action="store_true")
    args=parser.parse_args()
    if bool(args.reuse)!=bool(args.digest) or (args.reuse and not args.binaries) or (args.run and not args.reuse):
        parser.error("Use --binaries --reuse REQUEST --digest SHA256 before --run")
    with tempfile.TemporaryDirectory(prefix="qa-rust-",dir=".") as d:
        submit(args,Path(d))
