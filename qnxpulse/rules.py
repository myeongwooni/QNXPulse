"""QNXPulse rule database.

Every rule encodes one concrete difference between a Linux code base and QNX
SDP 8.0.  Facts in the rule bodies were taken from the QNX SDP 8.0
documentation set (the URLs are kept on each rule so a reviewer can verify
them); ``docs/QNX-REFERENCE.md`` collects the same sources in one table.

The database is plain data: the analyser (``scanner.py``) only knows how to
apply a rule, never what it means.  Adding a rule therefore never requires
touching the analyser.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Sequence

# --------------------------------------------------------------------------
# Documentation anchors (all verified against the QNX SDP 8.0 docs on
# 2026-12-12; see docs/QNX-REFERENCE.md).
# --------------------------------------------------------------------------

DOC_QNXPORTS = "https://github.com/qnx-ports/build-files"
DOC_MIGRATION_C = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/c_apps.html"
)
DOC_MIGRATION_BSP = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/bsps.html"
)
DOC_IOSOCK_MIGRATION = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.qnxsdp.migration/topic/migrate_app.html"
)
DOC_IONOTIFY = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/i/ionotify.html"
)
DOC_MKIFS = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkifs.html"
)
DOC_QCC = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/q/qcc.html"
)
DOC_PROCNTO = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/p/procnto.html"
)
DOC_MKQNXIMAGE = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkqnximage.html"
)
DOC_SECPOL_LANG = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/secpol_language.html"
)
DOC_SECPOL_USE = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/using_security_policies.html"
)
DOC_PTHREAD_PROTOCOL = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/p/pthread_mutexattr_setprotocol.html"
)
DOC_PROCMGR_ABILITY = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/p/procmgr_ability.html"
)
DOC_THREADCTL = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/threadctl.html"
)
DOC_SLOG2_REGISTER = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/s/slog2_register.html"
)
DOC_SLOGGER2 = (
    "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slogger2.html"
)
DOC_DISCONTINUATION = (
    "https://qdn.qnx.com/developers/docs/relnotes8.0/com.qnx.doc.discontinuation_notice/topic/networking.html"
)


# --------------------------------------------------------------------------
# Rule model
# --------------------------------------------------------------------------


SEVERITY_WEIGHTS = {
    "critical": 18,
    "high": 10,
    "medium": 5,
    "low": 2,
    "info": 0,
}

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}

CATEGORY_LABELS = {
    "portability": "Linux → QNX portability",
    "realtime": "Real-time behaviour",
    "security": "Security & privilege",
    "build": "Build system & toolchain",
    "observability": "Observability",
}


@dataclass(frozen=True)
class Rule:
    """A single static-analysis rule."""

    id: str
    title: str
    category: str
    severity: str
    message: str
    qnx: str
    fix: str
    patterns: Sequence[str]
    docs: Sequence[str] = ()
    extensions: Sequence[str] = ()          # empty -> all text files
    hot_path_only: bool = False             # only inside loops / hot threads
    requires_context: Sequence[str] = ()    # e.g. ("pthread_create",)
    excludes: Sequence[str] = ()            # suppress when any of these match the file
    tags: Sequence[str] = ()
    lint: bool = True                       # counted in the readiness score
    signal_handler_only: bool = False       # only inside a registered signal handler
    exclude_paths: Sequence[str] = ()       # regex on the project-relative path

    @property
    def weight(self) -> int:
        return SEVERITY_WEIGHTS.get(self.severity, 0)


# --------------------------------------------------------------------------
# Portability: Linux-only interfaces and glibc-isms
# --------------------------------------------------------------------------

PORTABILITY_RULES: list[Rule] = [
    Rule(
        id="QPX101",
        title="epoll is not part of the QNX 8.0 C library",
        category="portability",
        severity="critical",
        message=(
            "epoll_create/epoll_create1/epoll_ctl/epoll_wait are Linux interfaces. "
            "QNX 8.0 has no epoll in libc."
        ),
        qnx=(
            "Use select()/poll() (both built on the same IO_NOTIFY message as QNX's "
            "ionotify()), or the ionotify()+MsgRegisterEvent() pair when you want to mix "
            "file descriptors with QNX messaging. If you want to keep the epoll source "
            "shape, build the official qnx-ports/epoll port and link it."
        ),
        fix=(
            "#include <sys/iofunc.h>\n"
            "// replace the epoll loop with select()/ionotify():\n"
            "ionotify(fd, _NOTIFY_ACTION_POLLARM, _NOTIFY_COND_INPUT, &event);"
        ),
        patterns=[
            r"\bepoll_create1\s*\(",
            r"\bepoll_create\s*\(",
            r"\bepoll_ctl\s*\(",
            r"\bepoll_wait\s*\(",
            r"#\s*include\s*<\s*sys/epoll\.h\s*>",
        ],
        docs=[DOC_QNXPORTS, DOC_IONOTIFY],
        tags=["epoll", "qnx-ports"],
    ),
    Rule(
        id="QPX102",
        title="inotify_* moved out of libc into libfsnotify.so on QNX 8.0",
        category="portability",
        severity="high",
        message=(
            "In QNX SDP 8.0 the inotify_* functions (inotify_init, inotify_add_watch, …) "
            "are no longer in libc; they moved to a separate library, libfsnotify.so, and "
            "need the 'Filesystem Notifications (inotify) Support' target package "
            "(com.qnx.qnx800.target.fs.notify, service fsevmgr)."
        ),
        qnx=(
            "Link with -l fsnotify and make sure fsevmgr is running and in the image. "
            "Notifications delivered through poll()/select() need fsevmgr >= "
            "0.0.2.03077 (SDP 8.0.3 back-port / 8.0.5); on older images the descriptor "
            "never reports readable. For a pure QNX design prefer ionotify() on your own "
            "resource manager, or watch a channel instead of a directory."
        ),
        fix=(
            "qcc ... -l fsnotify\n"
            "// buildfile: com.qnx.qnx800.target.fs.notify package + fsevmgr in the IFS\n"
            "// or: ionotify(fd, _NOTIFY_ACTION_EDGEARM, _NOTIFY_COND_INPUT, &event);"
        ),
        patterns=[
            r"\binotify_init1?\s*\(",
            r"\binotify_add_watch\s*\(",
            r"\binotify_rm_watch\s*\(",
            r"#\s*include\s*<\s*sys/inotify\.h\s*>",
        ],
        docs=[DOC_MIGRATION_C, DOC_IONOTIFY],
        tags=["inotify", "libfsnotify", "fsevmgr"],
    ),
    Rule(
        id="QPX103",
        title="eventfd has no QNX 8.0 equivalent",
        category="portability",
        severity="high",
        message="eventfd()/eventfd_write() are Linux-only. QNX 8.0 does not provide them.",
        qnx=(
            "Use a QNX channel plus MsgSendPulse()/MsgDeliverEvent() to wake a thread, a "
            "POSIX pipe when the wake-up must show up in select(), or a condition "
            "variable (pthread_cond_t / SyncCondvarWait) for intra-process signalling."
        ),
        fix=(
            "int ch = ChannelCreate(0);\n"
            "MsgSendPulse(coid, SIGEV_PULSE_PRIO_INHERIT, PULSE_WAKE, 0);"
        ),
        patterns=[r"\beventfd\s*\(", r"\beventfd_write\s*\(", r"\beventfd_read\s*\("],
        docs=[DOC_IONOTIFY, "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.sys_arch/topic/ipc.html"],
        tags=["eventfd", "ipc"],
    ),
    Rule(
        id="QPX104",
        title="signalfd is Linux-only; use sigwaitinfo() on QNX",
        category="portability",
        severity="high",
        message=(
            "signalfd() lets a Linux program read signals as file descriptors. QNX 8.0 "
            "does not implement it."
        ),
        qnx=(
            "Block the signals with pthread_sigmask() and collect them with "
            "sigwaitinfo()/sigtimedwait() in a dedicated thread; that thread can also "
            "MsgReceive() with a timeout, so signal handling stays inside the QNX "
            "message-passing model."
        ),
        fix=(
            "sigset_t set; sigemptyset(&set); sigaddset(&set, SIGTERM);\n"
            "pthread_sigmask(SIG_BLOCK, &set, NULL);\n"
            "siginfo_t info; sigwaitinfo(&set, &info);"
        ),
        patterns=[r"\bsignalfd\s*\(", r"#\s*include\s*<\s*sys/signalfd\.h\s*>"],
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/s/sigwaitinfo.html"],
        tags=["signalfd", "signals"],
    ),
    Rule(
        id="QPX105",
        title="timerfd is Linux-only; use POSIX timers or TimerTimeout()",
        category="portability",
        severity="high",
        message="timerfd_create()/timerfd_settime() are Linux interfaces.",
        qnx=(
            "Use timer_create(CLOCK_MONOTONIC, …) with SIGEV_SIGNAL/SIGEV_PULSE, "
            "clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, …) for drift-free periods, "
            "or the QNX kernel call TimerTimeout() when the timer belongs to a "
            "MsgReceive() loop."
        ),
        fix=(
            "timer_t t; struct itimerspec its = {0};\n"
            "timer_create(CLOCK_MONOTONIC, &sev, &t);\n"
            "its.it_value.tv_nsec = 1000000; its.it_interval.tv_nsec = 1000000;\n"
            "timer_settime(t, 0, &its, NULL);"
        ),
        patterns=[r"\btimerfd_create\s*\(", r"\btimerfd_settime\s*\(", r"#\s*include\s*<\s*sys/timerfd\.h\s*>"],
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timer_create.html"],
        tags=["timerfd", "timers"],
    ),
    Rule(
        id="QPX106",
        title="prctl() is a Linux process-control call",
        category="portability",
        severity="critical",
        message=(
            "prctl() and its PR_SET_* / PR_GET_* names (PR_SET_NAME, PR_SET_NO_NEW_PRIVS, "
            "PR_SET_TIMERSLACK, …) do not exist on QNX 8.0."
        ),
        qnx=(
            "For privileges use procmgr_ability() and a security policy type; for I/O "
            "privilege use ThreadCtl(_NTO_TCTL_IO_LEVEL, (void*)_NTO_IO_LEVEL_1) (needs "
            "PROCMGR_AID_IO); for the thread name use ThreadCtl(_NTO_TCTL_NAME, …); for "
            "scheduling use SchedSet()/pthread_setschedparam()."
        ),
        fix=(
            "ThreadCtl(_NTO_TCTL_NAME, \"sensor-acq\");\n"
            "procmgr_ability(0, PROCMGR_ADN_NONROOT | PROCMGR_AOP_ALLOW | "
            "PROCMGR_AID_PRIORITY, PROCMGR_AID_EOL);"
        ),
        patterns=[r"\bprctl\s*\(", r"\bPR_SET_[A-Z_]+\b", r"\bPR_GET_[A-Z_]+\b", r"#\s*include\s*<\s*sys/prctl\.h\s*>"],
        docs=[DOC_THREADCTL, DOC_PROCMGR_ABILITY],
        tags=["prctl", "privileges"],
    ),
    Rule(
        id="QPX107",
        title="fork()/clone() in a real-time service",
        category="portability",
        severity="high",
        message=(
            "clone()/__clone() are Linux kernel interfaces. fork() exists on QNX but "
            "copies the whole process address space and is a poor fit inside a "
            "latency-sensitive service."
        ),
        qnx=(
            "Use posix_spawn() (or spawn()) to start a helper with an explicit "
            "inheritance set; both keep the parent's address space untouched and are the "
            "documented way to launch processes from a QNX service."
        ),
        fix=(
            "posix_spawn(&pid, \"/proc/boot/helper\", NULL, NULL, argv, environ);"
        ),
        patterns=[r"\bclone\s*\(", r"\b__clone\s*\(", r"\bfork\s*\("],
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/p/posix_spawn.html"],
        tags=["fork", "process"],
    ),
    Rule(
        id="QPX108",
        title="systemd notification is not available on QNX",
        category="portability",
        severity="medium",
        message=(
            "systemd/sd-daemon.h, sd_notify(), sd_notifyf() and the NOTIFY_SOCKET "
            "protocol belong to Linux init systems."
        ),
        qnx=(
            "QNX starts services from the IFS startup script, from System Launch and "
            "Monitor (slm), or from your own supervisor; readiness is signalled by the "
            "service creating its channel (waitfor /dev/<name>) rather than by "
            "sd_notify()."
        ),
        fix=(
            "# startup-script\non -T sensor_fusion_t -u 30:30 /proc/boot/sensor-fusion-node\n"
            "waitfor /dev/sensor/fusion"
        ),
        patterns=[r"#\s*include\s*<\s*systemd/sd-daemon\.h\s*>", r"\bsd_notifyf?\s*\(", r"\bSD_LISTEN_FDS\b"],
        docs=[DOC_SECPOL_USE, "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.plms/topic/about.html"],
        tags=["systemd", "startup"],
    ),
    Rule(
        id="QPX109",
        title="Hard-coded Linux /proc and /sys paths",
        category="portability",
        severity="high",
        message=(
            "Paths such as /proc/self/stat, /proc/meminfo, /proc/cpuinfo or /sys/class/… "
            "come from Linux. QNX has a /proc filesystem, but it exposes a different set "
            "of files (per-process /proc/<pid>/…, /proc/boot, /proc/config…), and there "
            "is no sysfs."
        ),
        qnx=(
            "Read hardware state through the device's resource manager with devctl() or "
            "an ioctl, query the system with pidin/sysinfo(), and read boot parameters "
            "from /proc/config or the syspage. Device trees/PCI config come from the "
            "startup program and syspage, not from /sys."
        ),
        fix=(
            "// instead of /sys/class/gpio/... : devctl(fd, DCMD_..., &msg, sizeof msg, NULL)\n"
            "// instead of /proc/cpuinfo : sysinfo(SI_NUM_PROCESSORS, ...)"
        ),
        patterns=[r"\"\s*/proc/(?:self|\d|\{)[^\"]*\"", r"\"\s*/proc/(?:meminfo|cpuinfo|stat|uptime|loadavg)[^\"]*\"", r"\"\s*/sys/[^\"]*\"", r"fopen\s*\(\s*\"\s*/sys/"],
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.prog/topic/process_proc_filesystem.html"],
        tags=["proc", "sysfs"],
    ),
    Rule(
        id="QPX110",
        title="glibc-only helpers",
        category="portability",
        severity="medium",
        message=(
            "sys/sysinfo.h, get_nprocs(), gnu_get_libc_version(), mallinfo() and __GLIBC__ "
            "guards are glibc-specific; QNX ships its own libc."
        ),
        qnx=(
            "Use sysconf(_SC_NPROCESSORS_ONLN) or sysinfo(SI_NUM_PROCESSORS) for the CPU "
            "count and guard version-specific code on __QNX__ instead of __GLIBC__. Drop "
            "queries that only exist to report glibc internals."
        ),
        fix=(
            "long ncpu = sysconf(_SC_NPROCESSORS_ONLN);\n"
            "#if defined(__QNX__)\n/* QNX path */\n#endif"
        ),
        patterns=[r"#\s*include\s*<\s*sys/sysinfo\.h\s*>", r"\bget_nprocs\s*\(", r"\bgnu_get_libc_version\s*\(", r"\bmallinfo\s*\(", r"\b__GLIBC__\b"],
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/s/sysconf.html"],
        tags=["glibc"],
    ),
    Rule(
        id="QPX111",
        title="itoa()/ltoa()/ultoa() were removed from QNX 8.0 libc",
        category="portability",
        severity="high",
        message=(
            "QNX SDP 8.0 removed itoa(), ltoa(), lltoa(), ultoa(), ulltoa() and utoa() "
            "from stdlib.h (they were never standard C)."
        ),
        qnx="Format with snprintf() instead; it is the documented replacement and is safe for every integer width.",
        fix='char buf[24];\n snprintf(buf, sizeof buf, "%lld", (long long)value);',
        patterns=[r"\b(?:i|l|ll|ul|ull|u)toa\s*\("],
        docs=[DOC_MIGRATION_C],
        tags=["libc", "removed"],
    ),
    Rule(
        id="QPX112",
        title="_smalloc()/_scalloc() and friends were removed from QNX 8.0 libc",
        category="portability",
        severity="high",
        message="QNX SDP 8.0 removed _smalloc(), _scalloc(), _srealloc() and _sfree() from libc.",
        qnx="Use malloc()/calloc()/realloc()/free(), or the mmap-based allocator you already control.",
        fix="void *p = malloc(size);",
        patterns=[r"\b_s(?:malloc|calloc|realloc|free)\s*\("],
        docs=[DOC_MIGRATION_C],
        tags=["libc", "removed"],
    ),
    Rule(
        id="QPX113",
        title="Linux kernel headers cannot be used on QNX",
        category="portability",
        severity="critical",
        message="#include <linux/…>, <asm/…> or <mtd/…> pulls in Linux kernel internals.",
        qnx=(
            "QNX drivers talk to hardware through the QNX Driver Development Kit: a "
            "resource manager plus the device publisher's API, with MMIO mapped through "
            "mmap_device_memory()/mmap_device_io() and interrupts via InterruptAttach*()."
        ),
        fix="#include <sys/neutrino.h>\n#include <sys/iofunc.h>\n// map registers with mmap_device_memory()",
        patterns=[r"#\s*include\s*<\s*(?:linux|asm|mtd|video|sound)/[^>]+>"],
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.resmgr/topic/about.html"],
        tags=["kernel", "ddk"],
    ),
    Rule(
        id="QPX114",
        title="io_uring is Linux-only",
        category="portability",
        severity="high",
        message="io_uring_setup()/io_uring_enter() and liburing have no QNX 8.0 implementation.",
        qnx=(
            "Use asynchronous messages: MsgSend*() from a worker thread pool, or "
            "select()/ionotify() for descriptor readiness. QNX's IPC already avoids the "
            "syscall-per-operation cost io_uring was designed to hide."
        ),
        fix="// replace the ring with MsgSend()/MsgReceive() or a worker thread pool",
        patterns=[r"\bio_uring_\w+\s*\(", r"#\s*include\s*<\s*liburing\.h\s*>"],
        docs=[DOC_IONOTIFY],
        tags=["io_uring"],
    ),
    Rule(
        id="QPX115",
        title="CPU affinity through Linux cpu_set_t/sched_setaffinity",
        category="portability",
        severity="medium",
        message="sched_setaffinity()/pthread_setaffinity_np() with cpu_set_t are glibc/Linux interfaces.",
        qnx=(
            "Run masks on QNX are set per thread with "
            "ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET, &runmask) (a uint64_t bitmask), "
            "and the inherited mask with _NTO_TCTL_RUNMASK_GET_AND_SET_INHERIT."
        ),
        fix="uint64_t mask = 0x1; /* CPU 0 */\nThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET, &mask);",
        patterns=[r"\bsched_setaffinity\s*\(", r"\bcpu_set_t\b", r"\bCPU_SET\s*\("],
        docs=[DOC_THREADCTL],
        tags=["affinity", "smp"],
    ),
    Rule(
        id="QPX116",
        title="Legacy QNX networking (io-pkt / devnp-*) is discontinued",
        category="portability",
        severity="critical",
        message=(
            "QNX SDP 8.0 removed the io-pkt networking stack. devnp-* drivers, Qnet, "
            "telnet, ftp, dhclient and autoipd are listed as discontinued."
        ),
        qnx=(
            "Use the High-Performance Networking Stack (io-sock) with devs-* drivers, "
            "mount it at /dev/socket, and link applications against libsocket.so (there "
            "is no libsocket.a for io-sock)."
        ),
        fix=(
            "io-sock -m phy -m socket ... &\n"
            "waitfor /dev/socket\n"
            "ifconfig ...   # io-sock tools"
        ),
        patterns=[r"\bio-pkt\b", r"\bdevnp-[a-z0-9_\-]+", r"\bqnet\b"],
        docs=[DOC_MIGRATION_BSP, DOC_IOSOCK_MIGRATION, DOC_DISCONTINUATION],
        tags=["io-sock", "network"],
    ),
    Rule(
        id="QPX117",
        title="Static libsocket.a does not exist for io-sock",
        category="portability",
        severity="medium",
        message="io-sock only ships libsocket.so; the io-pkt-era libsocket.a is gone.",
        qnx="Link dynamically against libsocket.so (-l socket) and keep it in the IFS as a shared object.",
        fix="target_link_libraries(app socket)",
        patterns=[r"-Wl,-Bstatic[^\n]*-lsocket", r"libsocket\.a"],
        docs=[DOC_IOSOCK_MIGRATION],
        tags=["io-sock", "build"],
    ),
    Rule(
        id="QPX118",
        title="UNIX-domain credential passing differs under io-sock",
        category="portability",
        severity="medium",
        message=(
            "io-sock's UNIX-domain sockets come from FreeBSD: LOCAL_CREDS and SCM_CREDS "
            "behave differently from io-pkt, and accept()/connect() return EINTR where "
            "io-pkt returned ECONNABORTED/EISCONN."
        ),
        qnx=(
            "Re-check credential passing on io-sock, or pass peer credentials explicitly "
            "over QNX messaging (the connection ID of a channel identifies the peer)."
        ),
        fix="// prefer a QNX channel: the coid already identifies the client",
        patterns=[r"\bSCM_CREDS\b", r"\bLOCAL_CREDS\b", r"\bSO_PEERCRED\b"],
        docs=[DOC_IOSOCK_MIGRATION],
        tags=["io-sock", "unix-socket"],
    ),
    Rule(
        id="QPX119",
        title="Event-library dependency has an official QNX port",
        category="portability",
        severity="info",
        message=(
            "libevent / libev / libuv / Boost.Asio are not in the QNX 8.0 base image, but "
            "they are maintained as official qnx-ports."
        ),
        qnx=(
            "Build the port from github.com/qnx-ports/build-files (ports/libevent, "
            "ports/libev, ports/libuv, ports/asio) and stage it with -r/--repos so mkifs "
            "can pick the libraries up."
        ),
        fix="cd qnx-ports/build-files/ports/libevent && make QNX_TARGET=... install",
        patterns=[r"#\s*include\s*<\s*event2/", r"#\s*include\s*<\s*ev\.h\s*>", r"#\s*include\s*<\s*uv\.h\s*>", r"#\s*include\s*<\s*asio\.hpp\s*>"],
        docs=[DOC_QNXPORTS],
        lint=False,
        tags=["qnx-ports", "dependency"],
    ),
    Rule(
        id="QPX120",
        title="POSIX shared memory / mqueue usage crossed with Linux-only flags",
        category="portability",
        severity="low",
        message=(
            "shm_open()/mq_open() exist on QNX, but Linux-only extensions such as "
            "O_TMPFILE, MFD_CLOEXEC, memfd_create() and MQUEUE_…-specific ioctls do not."
        ),
        qnx=(
            "QNX provides shm_open()/mq_open() and additionally the native "
            "/dev/shmem namespace and MsgSend-based message queues; memfd_create() has no "
            "equivalent and should become a shm_open() file."
        ),
        fix='int fd = shm_open("/sensor_ring", O_CREAT | O_RDWR, 0666);',
        patterns=[r"\bmemfd_create\s*\(", r"\bO_TMPFILE\b", r"\bMFD_CLOEXEC\b"],
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/s/shm_open.html"],
        tags=["shm", "ipc"],
    ),
]


# --------------------------------------------------------------------------
# Real-time behaviour
# --------------------------------------------------------------------------

REALTIME_RULES: list[Rule] = [
    Rule(
        id="QRT201",
        title="Heap allocation on a real-time path",
        category="realtime",
        severity="high",
        message=(
            "malloc()/calloc()/realloc()/free() are called from a loop or a worker thread. "
            "On QNX the allocator is thread-safe, but it takes a lock and its worst-case "
            "time is not bounded — exactly the jitter a real-time service must avoid."
        ),
        qnx=(
            "Allocate everything at start-up: fixed-size pools, a ring buffer sized once, "
            "or mmap() of a pre-reserved region. QNX's allocator also supports "
            "mallopt() tuning, but a bounded pool is the deterministic answer."
        ),
        fix=(
            "static sample_t pool[RING_CAPACITY];   /* or a pool allocated in main() */\n"
            "sample_t *s = pool_acquire(&pool);     /* wait-free */"
        ),
        patterns=[r"\b(?:malloc|calloc|realloc|free)\s*\("],
        docs=[DOC_SLOG2_REGISTER, "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.system.tuning/topic/about.html"],
        hot_path_only=True,
        tags=["malloc", "jitter"],
    ),
    Rule(
        id="QRT202",
        title="Mutex without priority inheritance",
        category="realtime",
        severity="high",
        message=(
            "The file locks a mutex between threads of different priorities but never "
            "calls pthread_mutexattr_setprotocol(PTHREAD_PRIO_INHERIT). A medium-priority "
            "thread can then delay a high-priority one indefinitely."
        ),
        qnx=(
            "QNX implements the POSIX priority-inheritance protocol: initialise the "
            "attribute, call pthread_mutexattr_setprotocol(&attr, PTHREAD_PRIO_INHERIT) "
            "and create the mutex from it. PTHREAD_PRIO_PROTECT additionally needs "
            "PROCMGR_AID_PRIORITY to use a ceiling above the unprivileged maximum."
        ),
        fix=(
            "pthread_mutexattr_t attr;\n"
            "pthread_mutexattr_init(&attr);\n"
            "pthread_mutexattr_setprotocol(&attr, PTHREAD_PRIO_INHERIT);\n"
            "pthread_mutex_init(&lock, &attr);"
        ),
        patterns=[r"\bpthread_mutex_lock\s*\("],
        requires_context=["pthread_create"],
        excludes=[r"PTHREAD_PRIO_INHERIT", r"\bSyncMutexLock\s*\("],
        docs=[DOC_PTHREAD_PROTOCOL],
        tags=["priority inversion", "mutex"],
    ),
    Rule(
        id="QRT203",
        title="Relative sleep in a periodic loop",
        category="realtime",
        severity="medium",
        message=(
            "sleep()/usleep()/nanosleep() with a relative interval drifts: each wake-up "
            "adds the scheduling and work time to the period."
        ),
        qnx=(
            "Sleep against an absolute deadline with "
            "clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL), advancing "
            "'next' by a fixed period, or block in MsgReceive() with a TimerTimeout() "
            "sigevent so the wait and the IPC are one operation."
        ),
        fix=(
            "struct timespec next; clock_gettime(CLOCK_MONOTONIC, &next);\n"
            "for (;;) {\n"
            "    next.tv_nsec += PERIOD_NS;  /* normalise */\n"
            "    clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);\n"
            "    acquire();\n"
            "}"
        ),
        patterns=[r"\busleep\s*\(", r"\bnanosleep\s*\(", r"\bsleep\s*\("],
        hot_path_only=True,
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/clock_nanosleep.html"],
        tags=["timing", "drift"],
    ),
    Rule(
        id="QRT204",
        title="Thread created with the default scheduling policy",
        category="realtime",
        severity="medium",
        message=(
            "pthread_create() is called without an explicit scheduling policy/priority, "
            "so the thread inherits SCHED_OTHER semantics and no deterministic priority in "
            "the QNX scheduler."
        ),
        qnx=(
            "Set PTHREAD_EXPLICIT_SCHED with SCHED_FIFO or SCHED_RR and a priority in "
            "pthread_attr_t. On a default QNX system priorities 1-63 are unprivileged "
            "and 64-255 need PROCMGR_AID_PRIORITY (procnto -P sets the boundary)."
        ),
        fix=(
            "pthread_attr_t a; pthread_attr_init(&a);\n"
            "pthread_attr_setinheritsched(&a, PTHREAD_EXPLICIT_SCHED);\n"
            "pthread_attr_setschedpolicy(&a, SCHED_FIFO);\n"
            "struct sched_param sp = { .sched_priority = 40 };\n"
            "pthread_attr_setschedparam(&a, &sp);\n"
            "pthread_create(&tid, &a, worker, NULL);"
        ),
        patterns=[r"\bpthread_create\s*\("],
        excludes=[r"pthread_attr_setschedpolicy", r"\bSchedSet\s*\(", r"PTHREAD_EXPLICIT_SCHED"],
        docs=[DOC_PROCNTO, "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/p/pthread_attr_setschedpolicy.html"],
        tags=["scheduler", "priority"],
    ),
    Rule(
        id="QRT205",
        title="printf()/fprintf() used for logging in the hot path",
        category="realtime",
        severity="high",
        message=(
            "printf()/fprintf(stderr)/puts() format into a stdio buffer and write to a "
            "device or console, taking locks and possibly blocking on I/O. In a control "
            "loop this is both slow and non-deterministic."
        ),
        qnx=(
            "Use slog2: register a buffer set with slog2_register() and link -l slog2. "
            "slog2c() is the fastest call and is interrupt-safe; slog2fa() gives very fast "
            "formatted output without varargs interrupt use; slog2f() is the slowest and "
            "must not be used with interrupts disabled. Read the logs back with slog2info "
            "(slogger2 must be running)."
        ),
        fix=(
            "slog2_buffer_set_config_t cfg = { .num_buffers = 1,\n"
            "        .buffer_set_name = \"sensor\", .verbosity_level = SLOG2_INFO };\n"
            "slog2_buffer_t buf;\n"
            "slog2_register(&cfg, &buf, 0);\n"
            "slog2c(buf, 0, SLOG2_INFO, \"sample acquired\");"
        ),
        patterns=[r"\bprintf\s*\(", r"\bfprintf\s*\(\s*stderr", r"\bputs\s*\("],
        hot_path_only=True,
        excludes=[r"\bslog2[a-z]*\s*\("],
        exclude_paths=[r"(^|/)tools/", r"(^|/)tests?/", r"_probe\.c$", r"_test\.c$"],
        docs=[DOC_SLOG2_REGISTER, DOC_SLOGGER2],
        tags=["logging", "slog2"],
    ),
    Rule(
        id="QRT206",
        title="Wall-clock time used to measure intervals",
        category="realtime",
        severity="medium",
        message=(
            "gettimeofday()/time() follows the wall clock, which can jump when the system "
            "clock is stepped by NTP or by the user."
        ),
        qnx=(
            "Measure and schedule with clock_gettime(CLOCK_MONOTONIC) / "
            "clock_nanosleep(CLOCK_MONOTONIC). Use CLOCK_REALTIME only when you actually "
            "need calendar time, and CLOCK_MONOTONIC_RAW for drift analysis."
        ),
        fix="struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);",
        patterns=[r"\bgettimeofday\s*\(", r"\btime\s*\(\s*NULL\s*\)"],
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/clock_gettime.html"],
        tags=["clock", "timing"],
    ),
    Rule(
        id="QRT207",
        title="Busy-wait / spin loop instead of blocking",
        category="realtime",
        severity="medium",
        message=(
            "A spin loop (while (!flag); or sched_yield() inside a loop) burns CPU and, on "
            "a uniprocessor target, can starve the very thread it waits for."
        ),
        qnx=(
            "Block deterministically: MsgReceive()/MsgReceivePulse() for IPC, "
            "pthread_cond_wait()/SyncCondvarWait() for in-process signalling, or "
            "InterruptWait() when waiting on hardware."
        ),
        fix="MsgReceive(chid, &msg, sizeof msg, NULL);",
        patterns=[r"while\s*\(\s*!\s*\w+\s*\)\s*;", r"\bsched_yield\s*\("],
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgreceive.html"],
        tags=["blocking", "cpu"],
    ),
    Rule(
        id="QRT208",
        title="Blocking read/recv without a deadline in a real-time thread",
        category="realtime",
        severity="medium",
        message=(
            "read()/recv()/accept() without a timeout can block a control thread "
            "indefinitely if the peer disappears."
        ),
        qnx=(
            "On QNX, prefer a resource-manager channel with MsgReceive() plus a "
            "TimerTimeout() sigevent, or select()/poll() with a deadline; io-sock honours "
            "SO_RCVTIMEO if you must stay on sockets."
        ),
        fix="// TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, NULL, &deadline, NULL);",
        patterns=[r"\bread\s*\([^)]*\)", r"\brecv\s*\(", r"\baccept\s*\("],
        hot_path_only=True,
        exclude_paths=[r"(^|/)tools/", r"(^|/)tests?/", r"_probe\.c$", r"_test\.c$"],
        excludes=[r"O_NONBLOCK", r"SO_RCVTIMEO", r"poll\s*\(", r"select\s*\(", r"MsgReceive"],
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timertimeout.html"],
        tags=["blocking", "deadline"],
    ),
    Rule(
        id="QRT209",
        title="Non-async-signal-safe work inside a signal handler",
        category="realtime",
        severity="high",
        message=(
            "The signal handler calls malloc(), printf() or a mutex lock. POSIX allows "
            "only async-signal-safe functions there, and on QNX a blocking call inside a "
            "handler can deadlock the process."
        ),
        qnx=(
            "Hand the event to a thread: write one byte to a self-pipe, send "
            "MsgSendPulse() to a channel, or use Sigevent with SIGEV_PULSE so ordinary "
            "thread context does the work. slog2c() and slog2fa() are interrupt-safe if "
            "you must log from the handler."
        ),
        fix="static void on_signal(int sig) { MsgSendPulse(coid, -1, PULSE_SIGNAL, sig); }",
        patterns=[r"\b(?:malloc|calloc|free|printf|fprintf|pthread_mutex_lock|syslog)\s*\("],
        hot_path_only=False,
        signal_handler_only=True,
        requires_context=["signal", "sigaction"],
        docs=[DOC_SLOG2_REGISTER],
        tags=["signal", "safety"],
    ),
    Rule(
        id="QPX121",
        title="nice()/setpriority() do not drive the QNX scheduler",
        category="realtime",
        severity="medium",
        message="nice() and setpriority() are Linux/BSD scheduling hints; QNX scheduling is priority based (0-255).",
        qnx=(
            "Set the priority with SchedSet(SCHED_FIFO, priority) or "
            "pthread_setschedparam(); use SchedGet() to read it back. Priorities above the "
            "unprivileged ceiling need PROCMGR_AID_PRIORITY."
        ),
        fix="SchedSet(0, 0, SCHED_FIFO, 40);  /* pid 0, tid 0 = calling thread */",
        patterns=[r"\bnice\s*\(", r"\bsetpriority\s*\("],
        docs=[DOC_PROCNTO],
        tags=["scheduler"],
    ),
]


# --------------------------------------------------------------------------
# Security and privilege
# --------------------------------------------------------------------------

SECURITY_RULES: list[Rule] = [
    Rule(
        id="QSEC301",
        title="Service expects to run as root",
        category="security",
        severity="high",
        message=(
            "The program calls setuid(0)/seteuid(0) or assumes it runs as uid 0. On QNX 8.0 "
            "a service should get exactly the abilities it needs, not the whole root set."
        ),
        qnx=(
            "Start the service with its own user and security type from the startup "
            "script ('on -u 30:30 -T sensor_fusion_t /proc/boot/app'), list the abilities "
            "it needs in the security policy, and drop the root assumption."
        ),
        fix=(
            "# startup-script\n"
            "on -u 30:30 -T sensor_fusion_t /proc/boot/sensor-fusion-node\n"
            "# secpol: allow sensor_fusion_t self:ability { priority; }"
        ),
        patterns=[r"\bset(?:e)?uid\s*\(\s*0\s*\)", r"geteuid\s*\(\s*\)\s*!=\s*0"],
        docs=[DOC_SECPOL_USE, DOC_PROCMGR_ABILITY],
        tags=["root", "privilege"],
    ),
    Rule(
        id="QSEC303",
        title="Raw physical memory mapping without an ability",
        category="security",
        severity="high",
        message=(
            "mmap_device_memory()/mmap_device_io()/open(\"/dev/mem\") map physical memory. "
            "Without an explicit ability the mapping is only allowed for root, and with "
            "root it is allowed for every address."
        ),
        qnx=(
            "Grant just the needed range in the security policy "
            "(allow app_t self:ability { mem_phys:0x1200000-0x1201000 };), keep the process "
            "non-root, and map only the registers you use."
        ),
        fix="allow sensor_t self:ability {\n    mem_phys:0x1200000-0x1200fff\n};",
        patterns=[r"\bmmap_device_memory\s*\(", r"\bmmap_device_io\s*\(", r"\"\s*/dev/mem\s*\""],
        docs=[DOC_SECPOL_LANG],
        tags=["mem_phys", "mmio"],
    ),
    Rule(
        id="QSEC304",
        title="Environment used for privileged decisions",
        category="security",
        severity="low",
        message="getenv() values (PATH, LD_PRELOAD, device paths) are attacker-controlled when the service can be launched by another user.",
        qnx=(
            "Prefer compile-time or policy-provided configuration; on QNX the startup "
            "script and security policy give you a trusted configuration channel, and "
            "pathtrust protects privileged processes from PATH/LD_* games."
        ),
        fix="// read the device path from the startup script argument, not from getenv()",
        patterns=[r"\bgetenv\s*\("],
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.security.system/topic/manual/pathtrust.html"],
        tags=["env", "pathtrust"],
    ),
]


# --------------------------------------------------------------------------
# Build system and toolchain
# --------------------------------------------------------------------------

BUILD_RULES: list[Rule] = [
    Rule(
        id="QB201",
        title="-pthread is unnecessary on QNX",
        category="build",
        severity="low",
        message=(
            "qcc prints \"Ignoring '-pthread' as it is unnecessary for QNX\". Threads are "
            "part of libc, so the flag only adds noise (and confuses -Werror builds)."
        ),
        qnx="Drop -pthread; include <pthread.h> and link libc (implicit). Keep the includes and the pthread calls.",
        fix="find_package(Threads)   # not needed on QNX\n# remove -pthread from CFLAGS/CXXFLAGS",
        patterns=[r"(?<![\w-])-pthread\b", r"\bThreads::Threads\b"],
        extensions=[".txt", ".cmake", ".mk", "Makefile", ".sh"],
        docs=[DOC_QCC],
        tags=["flags"],
    ),
    Rule(
        id="QB202",
        title="Linux helper libraries are folded into libc on QNX",
        category="build",
        severity="medium",
        message=(
            "On QNX 8.0, dlopen()/pthread_*/POSIX timers live in libc. Linking -lrt, "
            "-lpthread or -ldl refers to libraries that the QNX toolchain does not ship, "
            "so the link fails."
        ),
        qnx=(
            "Remove -lrt/-lpthread/-ldl. Keep -lm, -lsocket (io-sock), -lslog2 and any "
            "qnx-ports libraries you staged."
        ),
        fix="target_link_libraries(app m socket slog2)",
        patterns=[r"-l\s*(?:rt|pthread|dl)\b", r"\b(?:rt|pthread|dl)\s*\)"],
        extensions=[".txt", ".cmake", ".mk", "Makefile"],
        docs=[DOC_QCC, DOC_IOSOCK_MIGRATION],
        tags=["link", "libraries"],
    ),
    Rule(
        id="QB203",
        title="C++11/C++14 is no longer supported by QNX 8.0",
        category="build",
        severity="high",
        message=(
            "QNX SDP 8.0 ships libc++ and supports C++17 and C++20; support for C++11 and "
            "C++14 is discontinued. A -std=c++11/-std=c++14 build will not compile against "
            "the 8.0 C++ runtime."
        ),
        qnx="Move to -std=c++17 (default is gnu++17). Add -D_QNX_SOURCE to expose POSIX APIs that -std= hides.",
        fix="set(CMAKE_CXX_STANDARD 17)\nset(CMAKE_CXX_STANDARD_REQUIRED ON)\nadd_compile_definitions(_QNX_SOURCE)",
        patterns=[r"-std\s*=\s*(?:gnu\+\+|c\+\+)(?:11|14)\b", r"CXX_STANDARD\s+1[14]\b", r"CMAKE_CXX_STANDARD\s+1[14]\b"],
        extensions=[".txt", ".cmake", ".mk", "Makefile"],
        docs=[DOC_MIGRATION_C],
        tags=["c++", "standard"],
    ),
    Rule(
        id="QB204",
        title="-std= hides POSIX declarations: define _QNX_SOURCE",
        category="build",
        severity="medium",
        message=(
            "With a strict -std=c17/c++17 the C library hides functions that are not part "
            "of that ISO standard — including POSIX ones. QNX documents -D_QNX_SOURCE for "
            "this."
        ),
        qnx="Add -D_QNX_SOURCE to the compile definitions whenever you pass -std= explicitly.",
        fix="add_compile_options(-std=c++17 -D_QNX_SOURCE)",
        patterns=[r"-std\s*=\s*(?:c|c\+\+|gnu\+\+|gnu)(?:11|17|20|99)\b"],
        excludes=[r"_QNX_SOURCE"],
        extensions=[".txt", ".cmake", ".mk", "Makefile"],
        docs=[DOC_QCC],
        tags=["standards"],
    ),
    Rule(
        id="QB205",
        title="Host compiler used for a cross-compiled target",
        category="build",
        severity="medium",
        message=(
            "The build picks gcc/clang from the host or never sets CMAKE_SYSTEM_NAME, so it "
            "produces host binaries rather than QNX 8.0 objects."
        ),
        qnx=(
            "Cross-compile with qcc/q++ and an explicit target: "
            "qcc -V gcc_ntoaarch64le or gcc_ntox86_64, driven from a CMake toolchain file "
            "with CMAKE_SYSTEM_NAME QNX. QNXPulse can generate that file: "
            "'qnxpulse buildfile <dir>' writes qnx800-toolchain.cmake."
        ),
        fix=(
            "cmake -B build -DCMAKE_TOOLCHAIN_FILE=cmake/qnx800-toolchain.cmake\n"
            "# toolchain: set(CMAKE_C_COMPILER qcc) / CMAKE_CXX_COMPILER q++"
        ),
        patterns=[r"CMAKE_C_COMPILER\s+[\"']?(?:/usr/bin/)?(?:gcc|clang)", r"CMAKE_CXX_COMPILER\s+[\"']?(?:/usr/bin/)?(?:g\+\+|clang\+\+)"],
        extensions=[".txt", ".cmake"],
        docs=[DOC_QCC],
        tags=["toolchain"],
    ),
    Rule(
        id="QB206",
        title="CMake never declares the QNX system",
        category="build",
        severity="medium",
        message="CMAKE_SYSTEM_NAME is not set to QNX, so CMake keeps the host platform modules.",
        qnx="set(CMAKE_SYSTEM_NAME QNX) plus CMAKE_SYSTEM_VERSION 8.0 and the processor, then let qcc resolve the target.",
        fix="set(CMAKE_SYSTEM_NAME QNX)\nset(CMAKE_SYSTEM_VERSION 8.0)\nset(CMAKE_SYSTEM_PROCESSOR aarch64)",
        patterns=[r"\bCMAKE_SYSTEM_NAME\b"],
        extensions=[".txt", ".cmake"],
        excludes=[r"QNX"],
        lint=False,
        docs=[DOC_QCC],
        tags=["cmake"],
    ),
    Rule(
        id="QB207",
        title="Linux pkg-config / rpath assumptions",
        category="build",
        severity="low",
        message="pkg-config paths such as /usr/lib/x86_64-linux-gnu/pkgconfig and -Wl,-rpath,/usr/lib do not exist on a QNX target.",
        qnx="Use PKG_CONFIG_SYSROOT_DIR/PKG_CONFIG_LIBDIR pointing at $QNX_TARGET, and let the IFS carry the libraries (no rpath on the target).",
        fix="export PKG_CONFIG_SYSROOT_DIR=$QNX_TARGET",
        patterns=[r"pkg-config", r"-Wl,-rpath"],
        extensions=[".txt", ".cmake", ".mk", "Makefile", ".sh"],
        docs=[DOC_MKIFS],
        tags=["pkg-config"],
    ),
    Rule(
        id="QB208",
        title="GNU-only warning flags",
        category="build",
        severity="low",
        message="Flags such as -Wl,--as-needed or -fstack-clash-protection are GNU/Linux linker and compiler features; qcc's GNU toolchain ignores or rejects some of them.",
        qnx="Keep portable flags; QNXPulse's validator checks the flags that matter for QNX (-V target, -D_QNX_SOURCE, -std) and leaves the rest to qcc.",
        fix="add_compile_options(-Wall -Wextra)",
        patterns=[r"-Wl,--as-needed", r"-fstack-clash-protection", r"-march=native"],
        extensions=[".txt", ".cmake", ".mk", "Makefile"],
        docs=[DOC_QCC],
        tags=["flags"],
    ),
]


# --------------------------------------------------------------------------
# Observability
# --------------------------------------------------------------------------

OBSERVABILITY_RULES: list[Rule] = [
    Rule(
        id="QOBS401",
        title="syslog()/perror() as the only logging path",
        category="observability",
        severity="low",
        message=(
            "syslog()/perror() go through the logging daemon and lose the timestamped, "
            "per-process buffered record that QNX's slog2 provides."
        ),
        qnx=(
            "slogger2 + slog2_* keep high-rate logs in shared RAM (so a crash does not lose "
            "them) and slog2info can read them back or follow them live."
        ),
        fix="slog2c(buf, 0, SLOG2_ERROR, \"device open failed\");",
        patterns=[r"\bsyslog\s*\(", r"\bperror\s*\("],
        docs=[DOC_SLOG2_REGISTER, DOC_SLOGGER2],
        tags=["logging"],
    ),
    Rule(
        id="QOBS402",
        title="No tracing hook for the instrumented kernel",
        category="observability",
        severity="info",
        message=(
            "The project starts a service but never emits trace events, so the QNX System "
            "Analysis Toolkit has nothing to correlate when you debug latency."
        ),
        qnx=(
            "Build an instrumented variant (procnto-smp-instr) and bracket the critical "
            "section with TraceEvent()/ATF (adaptive trace) so the SAT timeline shows "
            "kernel and user events together."
        ),
        fix="#ifdef __QNX__\nTraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, 1, \"sample start\");\n#endif",
        patterns=[r"\bpthread_create\s*\("],
        excludes=[r"TraceEvent", r"procnto-smp-instr"],
        lint=False,
        docs=["https://www.qnx.com/developers/docs/8.0/com.qnx.doc.sat/topic/about.html"],
        tags=["sat", "tracing"],
    ),
]


ALL_RULES: list[Rule] = [
    *PORTABILITY_RULES,
    *REALTIME_RULES,
    *SECURITY_RULES,
    *BUILD_RULES,
    *OBSERVABILITY_RULES,
]

RULES_BY_ID = {rule.id: rule for rule in ALL_RULES}


# --------------------------------------------------------------------------
# Positive signals: QNX 8.0 evidence that raise the score
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Signal:
    """A QNX-specific construct whose presence counts as porting evidence."""

    name: str
    pattern: str
    label: str
    docs: str
    tags: Sequence[str] = field(default_factory=tuple)


QNX_SIGNALS: list[Signal] = [
    Signal("neutrino-header", r"#\s*include\s*<\s*sys/neutrino\.h\s*>", "sys/neutrino.h kernel-call API", DOC_THREADCTL),
    Signal("channel", r"\bChannelCreate\s*\(", "QNX channel / MsgSend IPC", "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.sys_arch/topic/ipc.html"),
    Signal("msgreceive", r"\bMsgReceive\s*\(", "message-receive loop", "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgreceive.html"),
    Signal("resmgr", r"\bresmgr_attach\s*\(", "resource manager (resmgr_attach)", "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.resmgr/topic/about.html"),
    Signal("dispatch", r"\bdispatch_create\w*\s*\(", "dispatch layer", "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/d/dispatch_create.html"),
    Signal("slog2", r"\bslog2_(?:register|open|c|f|fa)\s*\(", "slog2 structured logging", DOC_SLOG2_REGISTER),
    Signal("ionotify", r"\bionotify\s*\(", "ionotify() readiness", DOC_IONOTIFY),
    Signal("ability", r"\bprocmgr_ability\s*\(", "procmgr_ability privilege control", DOC_PROCMGR_ABILITY),
    Signal("prio-inherit", r"PTHREAD_PRIO_INHERIT", "priority-inheritance mutex", DOC_PTHREAD_PROTOCOL),
    Signal("timer-timeout", r"\bTimerTimeout\s*\(", "TimerTimeout() kernel timer", "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timertimeout.html"),
    Signal("secpol", r"\bsecpol_", "secpol client API", DOC_SECPOL_LANG),
    Signal("secpol-policy", r"allow_attach\s+\w+_t\s+/", "typed security policy (allow_attach)", DOC_SECPOL_LANG),
    Signal("threadctl", r"\bThreadCtl\s*\(", "ThreadCtl() thread control", DOC_THREADCTL),
    Signal("monotonic", r"CLOCK_MONOTONIC", "monotonic clock", "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/clock_gettime.html"),
    Signal("neutrino-header-alt", r"#\s*include\s*<\s*sys/iofunc\.h\s*>", "sys/iofunc.h resource-manager API", "https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.resmgr/topic/about.html"),
]

SIGNAL_BONUS_PER_HIT = 2
SIGNAL_BONUS_CAP = 10


def iter_rules(category: str | None = None) -> Iterable[Rule]:
    """Yield rules, optionally filtered by category."""
    for rule in ALL_RULES:
        if category is None or rule.category == category:
            yield rule


def lint_rules() -> list[Rule]:
    """Rules that count toward the readiness score."""
    return [rule for rule in ALL_RULES if rule.lint]


def rule_table() -> list[dict]:
    """A serialisable table of every rule, for the CLI and the dashboard."""
    return [
        {
            "id": rule.id,
            "title": rule.title,
            "category": rule.category,
            "category_label": CATEGORY_LABELS.get(rule.category, rule.category),
            "severity": rule.severity,
            "weight": rule.weight,
            "lint": rule.lint,
            "message": rule.message,
            "qnx": rule.qnx,
            "fix": rule.fix,
            "docs": list(rule.docs),
            "tags": list(rule.tags),
        }
        for rule in ALL_RULES
    ]
