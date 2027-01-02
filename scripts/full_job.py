import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import signal
import select
import subprocess
import tempfile
import time
import zipfile

import build_tools
import routing


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(pin,path=None):
    p=path or Path(pin["path"])
    if not p.is_absolute() or not p.is_file() or p.stat().st_size>512*1024**2:
        raise ValueError()
    data=p.read_bytes()
    if digest(data)!=pin["sha256"]:
        raise ValueError()
    return data


def inside(root,name):
    p=(root/name).resolve()
    if not p.is_relative_to(root) or not p.is_file():
        raise ValueError()
    return p


def sdk(policy):
    vc=Path(policy["vc"])
    kits=Path(policy["kits"])
    version=policy["version"]
    if (os.name!="nt" or not vc.is_absolute() or not kits.is_absolute() or
        not re.fullmatch(r"10\.0\.\d+\.\d+",version)):
        raise ValueError()
    tools=vc/"bin/Hostx64/x64"
    lib=kits/"Lib"/version
    headers=kits/"Include"/version
    libs=[vc/"lib/x64",lib/"um/x64",lib/"ucrt/x64"]
    includes=[vc/"include",*(headers/k for k in ("ucrt","shared","um","winrt"))]
    for name in ("link.exe","cl.exe","lib.exe"):
        read({"sha256":policy["bin"][name]},tools/name)
    read({"sha256":policy["kernel"]},libs[1]/"kernel32.lib")
    read({"sha256":policy["ucrt"]},libs[2]/"ucrt.lib")
    if not all(p.is_dir() for p in libs+includes):
        raise ValueError()
    return tools,os.pathsep.join(map(str,libs)),os.pathsep.join(map(str,includes))


def stage_deny(root,paths,job):
    rev=job.get("advisoryRevision","")
    repo=root/"deps/cargo/advisory-dbs/advisory-db-3157b0e258782691"
    head=repo/".git/refs/heads/main"
    if (not re.fullmatch("[a-f0-9]{40}",rev) or not head.is_file() or
        head.read_text().strip()!=rev or not any((repo/"crates").glob("*/*.md"))):
        return "advisory_database"
    try:
        if os.name=="nt":
            read(job["git"])
            if Path(job["git"]["path"]).name.lower()!="git.exe":
                return "git_unverified"
    except (KeyError,OSError,ValueError,TypeError):
        return "git_unverified"
    try:
        shim=read(job["denyShim"])
        tools=root/"bin"
        tools.mkdir(exist_ok=True)
        ext=".exe" if os.name=="nt" else ""
        for name,data in (("approved-deny",paths["cargo-deny"].read_bytes()),("cargo-deny",shim)):
            path=tools/(name+ext)
            path.write_bytes(data)
            path.chmod(0o700)
        env=environment(root,paths,job)
        git=job["git"]["path"] if os.name=="nt" else "/usr/bin/git"
        try:
            commit=subprocess.check_output([git,"log","-1","--format=%H","HEAD"],env=env,
                                           cwd=repo,timeout=15,stderr=subprocess.DEVNULL)
        except (OSError,subprocess.SubprocessError):
            return "advisory_git"
        if commit.decode().strip()!=rev:
            return "advisory_database"
        result=subprocess.run([paths["cargo"],"deny","--version"],env=env,
                              cwd=root,capture_output=True,timeout=15)
        if result.returncode or result.stdout.decode().strip()!="cargo-deny "+job["tools"]["cargo-deny"]:
            return "deny_probe"
    except (KeyError,OSError,ValueError,subprocess.SubprocessError):
        return "deny_unverified"


def prerequisites(root,paths,job):
    if "browser" in job:
        try:
            if os.name!="nt":
                return "browser_unsupported"
            read(job["browser"])
        except (OSError,KeyError,TypeError,ValueError):
            return "browser_unverified"
    if "cargo-deny" in paths or "denyShim" in job:
        if failure:=stage_deny(root,paths,job):
            return failure
    if "msvc" in job:
        try:
            sdk(job["msvc"])
        except (OSError,ValueError,KeyError,TypeError):
            return "sdk_unverified"
    if job.get("linkProbe") or "msvc" in job:
        if "rustc" not in paths:
            return "compiler_required"
        env=environment(root,paths,job)
        try:
            link=subprocess.run([paths["rustc"],"--crate-name","probe","-"],input=b"fn main() {}",
                                env=env,cwd=root/"home",capture_output=True,timeout=45)
        except (OSError,subprocess.TimeoutExpired):
            return "link_unverified"
        if link.returncode:
            return "linker_missing" if re.search(rb"linker `[^`]+` not found",link.stderr) else "link_failed"
    if job.get("pnpmStore"):
        if "pnpm" not in paths:
            return "pnpm_required"
        if not any(p.is_file() and p.stat().st_size for p in (root/"deps/pnpm").rglob("files/*/*")):
            return "pnpm_store_empty"
    for name in job.get("cacheFiles",[]):
        try:
            inside(root/"deps",name)
        except ValueError:
            return "cache_file_missing"


def prepare(host,owner,job,paths,root,publish,pins):
    src=root/"src"
    reason="source_integrity"
    try:
        data=read(job["source"])
        reason="source_archive"
        build_tools.unpack(io.BytesIO(data),src)
        reason="entry_missing"
        for step in job["steps"]:
            inside(src,step[0])
        reason="lock_mismatch"
        for name,expected in job["locks"].items():
            if digest(inside(src,name).read_bytes())!=expected:
                raise ValueError()
        reason="cache_integrity"
        pin=job["cache"]
        key=[owner,platform.system(),platform.machine(),job.get("msvc"),job["locks"],job["tools"],pin["sha256"],
             {name:pins[name]["sha256"] for name in paths}]
        cache=Path(host["jobCache"])
        if not cache.is_absolute():
            raise ValueError()
        target=cache/digest(json.dumps(key,sort_keys=True).encode())
        hit=target.exists()
        data=read(pin,target if hit else None)
        reason="cache_archive"
        build_tools.unpack(io.BytesIO(data),root/"deps")
        if failure:=prerequisites(root,paths,job):
            return dict(state="blocked",reason=failure,starts=0)
        if publish and not hit:
            cache.mkdir(mode=0o700,parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=cache,delete=False) as f:
                f.write(data)
            tmp=Path(f.name)
            try:
                tmp.replace(target)
            finally:
                tmp.unlink(missing_ok=True)
        return dict(state="ready",cache="hit" if hit else "cold")
    except (OSError,ValueError,zipfile.BadZipFile):
        return dict(state="blocked",reason=reason,starts=0)


def environment(root,paths,job):
    win=os.name=="nt"
    home=root/"home"
    home.mkdir(exist_ok=True)
    tools=root/"bin"
    tools.mkdir(exist_ok=True)
    search=[tools,paths["node"].parent]
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR","COMSPEC") if k in os.environ}
    env.update(HOME=home,USERPROFILE=home,APPDATA=home,LOCALAPPDATA=home,TEMP=home,TMP=home,TMPDIR=home,
               CARGO_HOME=root/"deps/cargo",CARGO_NET_OFFLINE="true",RUSTUP_AUTO_INSTALL="0",
               CARGO_BUILD_JOBS="4",COREPACK_ENABLE_NETWORK="0",PNPM_CONFIG_OFFLINE="true",
               PNPM_CONFIG_CACHE_DIR=root/"deps/metadata",PNPM_CONFIG_IGNORE_SCRIPTS="true",PNPM_CONFIG_STORE_DIR=root/"deps/pnpm",
               PNPM_CONFIG_PM_ON_FAIL="error",CI="true")
    if "browser" in job:
        for key in ("ProgramFiles","ProgramFiles(x86)","ProgramW6432","SystemDrive","ProgramData",
                    "PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS","PATHEXT","OS","CommonProgramFiles"):
            if key in os.environ:
                env[key]=os.environ[key]
        for key,leaf in (("LOCALAPPDATA","AppData/Local"),("APPDATA","AppData/Roaming"),("TEMP","tmp")):
            env[key]=home/leaf
            env[key].mkdir(parents=True,exist_ok=True)
        env.update(TMP=env["TEMP"],TMPDIR=env["TEMP"],VEGA_SMOKE_BROWSER=job["browser"]["path"])
    if "pnpm" in paths and not (root/"pm").exists():
        build_tools.unpack(paths["pnpm"],root/"pm")
        shim=tools/("pnpm.cmd" if win else "pnpm")
        shim.write_text('@"%TITAN_NODE%" "%TITAN_PM%" %*\n' if win else '#!/bin/sh\nexec "$TITAN_NODE" "$TITAN_PM" "$@"\n')
        shim.chmod(0o700)
    if "pnpm" in paths:
        env.update(TITAN_NODE=paths["node"],TITAN_PM=root/"pm/bin/pnpm.mjs")
    for k in ("cargo","rustc"):
        if k in paths:
            search.insert(1,paths[k].parent)
    if "rustc" in paths:
        env.update(RUSTC=paths["rustc"],RUSTDOC=paths["rustc"].with_name("rustdoc.exe" if win else "rustdoc"))
    if "msvc" in job:
        compiler,env["LIB"],env["INCLUDE"]=sdk(job["msvc"])
        search.insert(1,compiler)
        env["CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_LINKER"]=compiler/"link.exe"
    if "cargo-deny" in paths:
        env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT="0")
        if win:
            search.append(Path(job["git"]["path"]).parent)
    if "android" in job:
        env.update(JAVA_HOME=job["android"]["jdk"],ANDROID_HOME=job["android"]["sdk"],
                   VEGA_MAVEN_MIRROR=job["android"]["mirror"],VEGA_ANDROID_REQUIRED="1",
                   GRADLE_USER_HOME=root/"src/target/gradle-user-home")
    if win:
        system=Path(env["SYSTEMROOT"])/"System32"
        search.extend([system,system/"WindowsPowerShell"/"v1.0"])
    else:
        search.extend(["/usr/bin","/bin"])
    env["PATH"]=os.pathsep.join(map(str,search))
    return {k:str(v) for k,v in env.items()}


def run_step(argv,*,cwd,env,stdout,timeout):
    if os.name=="nt":
        from native_windows import build_step
        return build_step(argv,cwd,env,stdout,timeout)
    with subprocess.Popen(argv,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=stdout,
                          stderr=subprocess.STDOUT,start_new_session=True) as child:
        try:
            if hasattr(os,"pidfd_open"):
                fd=os.pidfd_open(child.pid)
                try:
                    poll=select.poll()
                    poll.register(fd,select.POLLIN)
                    if not poll.poll(int(timeout*1000)):
                        raise subprocess.TimeoutExpired(argv,timeout)
                finally:
                    os.close(fd)
                code=child.wait()
            else:
                code=child.wait(timeout)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid,signal.SIGKILL)
            child.wait()
            raise
        return subprocess.CompletedProcess(argv,code)


def node_test(job):
    steps=job["steps"]
    return (job["nodeTest"] is True and len(steps)==1 and len(steps[0])==1
            and re.fullmatch(r"[a-zA-Z0-9_./-]+\.test\.[cm]?js",steps[0][0])
            and re.fullmatch(r"(?:2[4-9]|[3-9][0-9])\.[0-9]+\.[0-9]+",job["tools"]["node"]))


def execute(host,owner,job,paths,publish,pins):
    with tempfile.TemporaryDirectory() as d:
        root=Path(d).resolve()
        result=prepare(host,owner,job,paths,root,publish,pins)
        if not publish or result["state"]!="ready":
            return result
        env=environment(root,paths,job)
        if "pnpm" in paths:
            env["NODE_COMPILE_CACHE"]=str(root/"node-cache")
        flags=["--test","--test-isolation=none","--test-reporter=tap"] if job.get("nodeTest") else []
        result["steps"]=[]
        for step in job["steps"]:
            started=time.monotonic()
            with tempfile.TemporaryFile() as log:
                try:
                    p=run_step([paths["node"],*flags,*step],env=env,cwd=root/"src",stdout=log,
                               timeout=job.get("timeoutSeconds",1200))
                except subprocess.TimeoutExpired:
                    result["steps"].append(dict(exit=124,ms=round((time.monotonic()-started)*1000)))
                    return dict(result,state="failed",reason="timeout")
                log.seek(max(0,log.tell()-65536))
                tail=log.read().decode(errors="replace")
            result["steps"].append(dict(exit=p.returncode,ms=round((time.monotonic()-started)*1000)))
            if p.returncode:
                stage=re.findall(r"^verify FAILED at: ([a-zA-Z (),-]{1,64})\r?$",tail,re.M)
                if stage and stage[-1] in {"format","lint (code health)","tests (code health)","install (desktop)",
                                           "lint (Rust)","lint (desktop)","tests (desktop)","type check (desktop)"}:
                    result["stage"]=stage[-1]
                for code in ("ERR_PNPM_NO_OFFLINE_TARBALL","ERR_PNPM_OUTDATED_LOCKFILE","ERR_PNPM_FETCH_403",
                             "ERR_PNPM_META_FETCH_FAIL","ERR_PNPM_UNSUPPORTED_ENGINE","ERR_PNPM_NO_OFFLINE_META",
                             "ERR_MODULE_NOT_FOUND","ENOENT","EACCES","ENOSPC","EPIPE"):
                    if code in tail:
                        result["code"]=code
                        break
                reason="step_failed"
                for token,code in (("ERR_PNPM_","pnpm"),("offline mode","cargo_offline"),
                                   ("no such command","cargo_plugin"),("MODULE_NOT_FOUND","node_module"),
                                   ("no matching package named","cargo_cache"),("is not installed","missing_tool"),
                                   ("not recognized","missing_tool"),("not found","missing_dependency")):
                    if token in tail:
                        reason=code
                        break
                return dict(result,state="failed",reason=reason)
        return dict(result,state="completed")


def submit(config,host,actor,owner,packet,ledger):
    name=packet.get("recipe")
    if set(packet)!={"op","key","recipe"} or not isinstance(name,str) or not re.fullmatch("[A-Za-z0-9_-]{1,96}",name):
        return dict(error="invalid",reason="recipe_only")
    job=host.get("jobs",{}).get(owner,{}).get(name)
    if not job or "workers" not in host["controller"]:
        return dict(error="denied")
    if ("node" not in job["tools"] or not job.get("locks") or not job.get("steps") or
        any(not isinstance(s,list) or not s or not all(isinstance(a,str) for a in s)
            or s[0].startswith("-") or not s[0].endswith((".js",".mjs",".cjs")) for s in job["steps"])):
        return dict(error="invalid",reason="recipe_policy")
    if "nodeTest" in job and not node_test(job):
        return dict(error="invalid",reason="recipe_policy")
    plan=dict(op=packet["op"],key=packet["key"],tools=job["tools"],
              requires=job.get("requires",[]),memoryMiB=job.get("memoryMiB",1),diskMiB=job.get("diskMiB",1))
    if packet["op"]=="work.job-preflight":
        with ledger(host) as db:
            taken=routing.busy(db)
        report,paths=routing.select(host,owner,plan,taken)
        if report.get("state")=="ready":
            pins=host["controller"]["workers"][report["worker"]]["pins"]
            report.update(execute(host,owner,job,paths,False,pins))
        return report
    identity=digest(json.dumps([name,job],sort_keys=True).encode())
    return routing.build(config,host,actor,owner,plan,lambda paths,pins:execute(host,owner,job,paths,True,pins),ledger,identity)
