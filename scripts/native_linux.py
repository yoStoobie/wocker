import ctypes as c
import errno
import os
import platform
import resource
import sys

libc = c.CDLL(None, use_errno=True)


def check(result):
    if result < 0:
        raise OSError(c.get_errno(), "isolation unavailable")
    return result


def restrict(executable):
    if platform.machine() != "x86_64":
        raise RuntimeError("unsupported ABI")
    version = check(libc.syscall(444, 0, 0, 1))
    if version < 3:
        raise RuntimeError("Landlock ABI 3 required")
    access = c.c_uint64((1 << 15)-1)
    rules = check(libc.syscall(444, c.byref(access), 8, 0))
    for path, rights in [(executable,5),("/lib64/ld-linux-x86-64.so.2",5),("/usr/lib",4),("/lib64",4),("/etc/ld.so.cache",4)]:
        if not os.path.exists(path):
            continue
        fd = os.open(path,os.O_PATH|os.O_CLOEXEC)
        rule = (c.c_uint64*2)(rights,fd)
        check(libc.syscall(445,rules,1,c.byref(rule),0))
        os.close(fd)
    check(libc.prctl(38,1,0,0,0))
    check(libc.syscall(446,rules,0))
    os.close(rules)

    class Filter(c.Structure):
        _fields_ = [("op",c.c_ushort),("yes",c.c_ubyte),("no",c.c_ubyte),("value",c.c_uint)]

    class Program(c.Structure):
        _fields_ = [("size",c.c_ushort),("rules",c.POINTER(Filter))]

    code = [(32,0,0,4),(21,1,0,0xc000003e),(6,0,0,0x80000000),(32,0,0,0)]
    pthread_flags = 0x003d0f00
    code.extend([(21,0,1,435),(6,0,0,0x50000|errno.ENOSYS),
                 (21,0,6,56),(32,0,0,20),(21,0,3,0),(32,0,0,16),
                 (21,0,1,pthread_flags),(6,0,0,0x7fff0000),(6,0,0,0x50000|errno.EPERM)])
    allowed = [0,1,2,3,4,5,7,8,9,10,11,12,13,14,15,17,19,20,21,24,25,28,35,39,59,60,63,72,
               79,89,96,97,98,99,102,104,107,108,131,158,186,202,218,228,229,230,231,
               257,262,267,269,273,302,318,332,334]
    for number in allowed:
        code.extend([(21,0,1,number),(6,0,0,0x7fff0000)])
    code.append((6,0,0,0x50000|errno.EPERM))
    array = (Filter*len(code))(*(Filter(*row) for row in code))
    program = Program(len(code),array)
    check(libc.prctl(22,2,c.byref(program),0,0))


if __name__ == "__main__":
    parent = os.getppid()
    check(libc.prctl(1,9,0,0,0))
    if parent==1 or os.getppid()!=parent or os.geteuid()==0:
        raise RuntimeError("unprivileged supervisor required")
    executable = sys.argv[1]
    if executable=="--qualify":
        restrict(sys.executable)
        os._exit(0)
    memory = int(sys.argv[2])*1048576
    for key, limit in [(resource.RLIMIT_AS,memory),(resource.RLIMIT_CORE,0),
                       (resource.RLIMIT_FSIZE,0),(resource.RLIMIT_CPU,10),(resource.RLIMIT_NOFILE,32)]:
        resource.setrlimit(key,(limit,limit))
    tasks = 0
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                with open(f"/proc/{pid}/status") as status:
                    fields = dict(line.split(":",1) for line in status if line.startswith(("Uid:","Threads:")))
                if int(fields["Uid"].split()[0])==os.getuid():
                    tasks += int(fields["Threads"])
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                continue
    limits = resource.getrlimit(resource.RLIMIT_NPROC)
    ceiling = min([tasks+16,512]+[value for value in limits if value!=resource.RLIM_INFINITY])
    resource.setrlimit(resource.RLIMIT_NPROC,(ceiling,ceiling))
    os.nice(5)
    restrict(executable)
    env={"TITAN_STATE":os.environ["TITAN_STATE"]}
    if "TITAN_TEMP" in os.environ:
        env.update({k:os.environ["TITAN_TEMP"] for k in ("TMPDIR","TMP","TEMP","TITAN_TEMP")})
    os.execve(executable,[executable,*sys.argv[3:]],env)
