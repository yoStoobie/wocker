import ctypes as c
from ctypes import wintypes as w
import msvcrt
import os
from pathlib import Path
import subprocess
import threading
import uuid
import preflight

kernel = c.WinDLL("kernel32",use_last_error=True)
kernel.CreateJobObjectW.restype = w.HANDLE
kernel.CreateProcessW.argtypes = [w.LPCWSTR,w.LPWSTR,c.c_void_p,c.c_void_p,w.BOOL,w.DWORD,
                                  c.c_void_p,w.LPCWSTR,c.c_void_p,c.c_void_p]


class Capabilities(c.Structure):
    _fields_ = [("sid",c.c_void_p),("caps",c.c_void_p),("count",w.DWORD),("reserved",w.DWORD)]


class Startup(c.Structure):
    _fields_ = [("size",w.DWORD),("reserved",w.LPWSTR),("desktop",w.LPWSTR),("title",w.LPWSTR),
                ("geometry",w.DWORD*7),("flags",w.DWORD),("show",w.WORD),("length",w.WORD),
                ("reserved2",c.c_void_p),("stdin",w.HANDLE),("stdout",w.HANDLE),("stderr",w.HANDLE),
                ("attributes",c.c_void_p)]


class Process(c.Structure):
    _fields_ = [("process",w.HANDLE),("thread",w.HANDLE),("pid",w.DWORD),("tid",w.DWORD)]


class Limits(c.Structure):
    _fields_ = [("processTime",c.c_int64),("jobTime",c.c_int64),("flags",w.DWORD),
                ("min",c.c_size_t),("max",c.c_size_t),("active",w.DWORD),("affinity",c.c_size_t),
                ("priority",w.DWORD),("scheduling",w.DWORD),("io",c.c_uint64*6),
                ("processBytes",c.c_size_t),("jobBytes",c.c_size_t),("peaks",c.c_size_t*2)]


def checked(value):
    if not value:
        raise c.WinError(c.get_last_error())


def close(handle):
    if handle:
        kernel.CloseHandle(w.HANDLE(handle))


def build_step(argv,cwd,env,stdout,timeout):
    job=w.HANDLE(kernel.CreateJobObjectW(None,None))
    checked(job.value)
    process=Process()
    startup=Startup()
    try:
        limits=Limits(flags=0x2000)
        checked(kernel.SetInformationJobObject(job,9,c.byref(limits),c.sizeof(limits)))
        size=c.c_size_t()
        kernel.InitializeProcThreadAttributeList(None,2,0,c.byref(size))
        attributes=c.create_string_buffer(size.value)
        checked(kernel.InitializeProcThreadAttributeList(attributes,2,0,c.byref(size)))
        startup.attributes=c.addressof(attributes)
        startup.size=c.sizeof(startup)
        startup.flags=0x100
        with open(os.devnull,"rb") as null:
            startup.stdin=msvcrt.get_osfhandle(null.fileno())
            startup.stdout=startup.stderr=msvcrt.get_osfhandle(stdout.fileno())
            handles=(w.HANDLE*2)(startup.stdin,startup.stdout)
            for key,value in [(0x20002,handles),(0x2000d,job)]:
                checked(kernel.UpdateProcThreadAttribute(attributes,0,key,c.byref(value),c.sizeof(value),None,None))
            block=c.create_unicode_buffer("".join(f"{k}={v}\0" for k,v in sorted(env.items(),key=lambda pair:pair[0].lower())))
            os.set_inheritable(null.fileno(),True)
            os.set_inheritable(stdout.fileno(),True)
            try:
                checked(kernel.CreateProcessW(str(argv[0]),c.create_unicode_buffer(subprocess.list2cmdline(argv)),None,None,
                                              True,0x08080400,block,str(cwd),c.byref(startup),c.byref(process)))
            finally:
                os.set_inheritable(stdout.fileno(),False)
        handle=w.HANDLE(process.process)
        wait=kernel.WaitForSingleObject(handle,min(int(timeout*1000),0xfffffffe))
        checked(wait in (0,258))
        checked(kernel.TerminateJobObject(job,124))
        accounting=(c.c_uint64*6)()
        for _ in range(500):
            checked(kernel.QueryInformationJobObject(job,1,c.byref(accounting),c.sizeof(accounting),None))
            if not accounting[5] & 0xffffffff:
                break
            kernel.Sleep(10)
        else:
            raise OSError("job termination unconfirmed")
        if wait==258:
            raise subprocess.TimeoutExpired(argv,timeout)
        code=w.DWORD()
        checked(kernel.GetExitCodeProcess(handle,c.byref(code)))
        return subprocess.CompletedProcess(argv,code.value)
    finally:
        close(process.thread)
        close(process.process)
        close(job.value)
        if startup.attributes:
            kernel.DeleteProcThreadAttributeList(attributes)


def windows_run(exe, memory, state, args=(), times=None, space=None):
    if c.sizeof(c.c_void_p)!=8:
        raise RuntimeError("64 bit required")
    name = "Titan."+uuid.uuid4().hex
    sid = c.c_void_p()
    identity = c.c_wchar_p(name)
    hr = c.windll.userenv.CreateAppContainerProfile(identity,identity,identity,None,0,c.byref(sid))
    if hr:
        raise OSError(hr,"AppContainer SID")
    text = w.LPWSTR()
    try:
        checked(c.windll.advapi32.ConvertSidToStringSidW(sid,c.byref(text)))
        system = Path(os.environ["SystemRoot"])
        subprocess.run([system/"System32"/"icacls.exe",exe,"/grant","*"+text.value+":(RX)"],
                       check=True,capture_output=True)
        if space:
            subprocess.run([system/"System32"/"icacls.exe",space.probe,"/grant","*"+text.value+":(RX)"],
                           check=True,capture_output=True)
            code,_=execute(space.probe,memory,state,system,sid,(),None,space)
            if not space.confirm(code):
                return 125,b""
        return execute(exe,memory,state,system,sid,args,times,space)
    finally:
        kernel.LocalFree(text)
        c.windll.advapi32.FreeSid(sid)
        result = c.windll.userenv.DeleteAppContainerProfile(identity)
        if result:
            raise OSError(result,"AppContainer cleanup unconfirmed")


def execute(exe,memory,state,system,sid,args,times,space):
    job = w.HANDLE(kernel.CreateJobObjectW(None,None))
    checked(job.value)
    read,write = os.pipe()
    requests=send=receive=replies=None
    process = Process()
    startup = Startup()
    try:
        limits = Limits(flags=0x2000|0x200|8,active=1,jobBytes=memory*1048576)
        checked(kernel.SetInformationJobObject(job,9,c.byref(limits),c.sizeof(limits)))
        rate = (w.DWORD*2)(5,max(1,10000//(os.cpu_count() or 1)))
        checked(kernel.SetInformationJobObject(job,15,rate,c.sizeof(rate)))
        size = c.c_size_t()
        kernel.InitializeProcThreadAttributeList(None,4,0,c.byref(size))
        attributes = c.create_string_buffer(size.value)
        checked(kernel.InitializeProcThreadAttributeList(attributes,4,0,c.byref(size)))
        startup.attributes = c.addressof(attributes)
        startup.size = c.sizeof(startup)
        startup.flags = 0x100
        os.set_inheritable(write,True)
        startup.stdout = msvcrt.get_osfhandle(write)
        startup.stderr = startup.stdout
        inherit=[startup.stdout]
        if space:
            requests,send=os.pipe()
            receive,replies=os.pipe()
            for fd in (send,receive):
                os.set_inheritable(fd,True)
            startup.stdin=msvcrt.get_osfhandle(receive)
            startup.stderr=msvcrt.get_osfhandle(send)
            inherit.extend([startup.stdin,startup.stderr])
        handles=(w.HANDLE*len(inherit))(*inherit)
        capabilities = Capabilities(sid.value,None,0,0)
        mitigation = c.c_uint64(1<<28)
        for key,value in [(0x20009,capabilities),(0x20002,handles),(0x2000d,job),(0x20007,mitigation)]:
            checked(kernel.UpdateProcThreadAttribute(attributes,0,key,c.byref(value),c.sizeof(value),None,None))
        local = os.environ["LOCALAPPDATA"]
        fields=dict(LOCALAPPDATA=local,SystemRoot=system,TITAN_STATE=state)
        if space:
            fields.update(TMP=space.root,TEMP=space.root)
        env=c.create_unicode_buffer("".join(f"{k}={v}\0" for k,v in sorted(fields.items(),key=lambda pair:pair[0].lower())))
        checked(kernel.CreateProcessW(str(exe),c.create_unicode_buffer(subprocess.list2cmdline([str(exe),*args])),None,None,
                                      True,0x08080400,env,str(exe.parent),c.byref(startup),c.byref(process)))
        os.close(write)
        write = None
        if space:
            os.close(send)
            os.close(receive)
            send=receive=None
            worker=space.start(os.fdopen(requests,"rb"),os.fdopen(replies,"wb"))
            requests=replies=None
        data = bytearray()

        def collect():
            with os.fdopen(read,"rb") as stream:
                if preflight.collect(stream,data,times):
                    kernel.TerminateJobObject(job,125)

        reader = threading.Thread(target=collect)
        reader.start()
        handle = w.HANDLE(process.process)
        if kernel.WaitForSingleObject(handle,15000)!=0:
            checked(kernel.TerminateJobObject(job,124))
            checked(kernel.WaitForSingleObject(handle,5000)==0)
        reader.join()
        if space:
            worker.join()
        read = None
        code = w.DWORD()
        checked(kernel.GetExitCodeProcess(handle,c.byref(code)))
        return code.value,bytes(data)
    finally:
        close(process.thread)
        close(process.process)
        close(job.value)
        if startup.attributes:
            kernel.DeleteProcThreadAttributeList(attributes)
        for fd in (read,write,requests,replies,send,receive):
            if fd is not None:
                os.close(fd)
