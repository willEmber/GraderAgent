from __future__ import annotations

import ctypes
import ctypes.util
import errno
import os
import pty
import resource
import selectors
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import regex

from grader.domain import InputStep, Limits, RunResult
from grader.indexer import decode
from grader.store import new_id


@dataclass
class RunSpec:
    argv: list[str]
    work: Path
    teacher: Path
    limits: Limits = field(default_factory=Limits)
    steps: list[InputStep] = field(default_factory=list)
    compile: bool = False
    stdin: bytes | None = None


class SandboxBackend(Protocol):
    def run(self, spec: RunSpec) -> RunResult: ...


class SandboxError(RuntimeError):
    pass


def seccomp_fd(compile: bool) -> int:
    library = ctypes.util.find_library("seccomp")
    if not library:
        raise SandboxError("libseccomp is required; execution refused")
    lib = ctypes.CDLL(library)
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    context = lib.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not context:
        raise SandboxError("seccomp initialization failed")
    # uv standalone Python builds may not expose os.memfd_create.
    with tempfile.TemporaryFile(prefix="grader-seccomp-") as stream:
        fd = os.dup(stream.fileno())
    blocked = [
        "ptrace",
        "mount",
        "umount2",
        "pivot_root",
        "bpf",
        "keyctl",
        "add_key",
        "request_key",
        "unshare",
        "setns",
        "reboot",
        "kexec_load",
        "init_module",
        "finit_module",
        "delete_module",
        "open_by_handle_at",
        "userfaultfd",
        "perf_event_open",
    ]
    if not compile:
        blocked += ["fork", "vfork", "clone", "clone3"]
    try:
        for name in blocked:
            syscall = lib.seccomp_syscall_resolve_name(name.encode())
            if (
                syscall >= 0
                and lib.seccomp_rule_add(context, 0x00050000 | errno.EPERM, syscall, 0) != 0
            ):
                raise SandboxError("seccomp rule construction failed")
        if lib.seccomp_export_bpf(context, fd) != 0:
            raise SandboxError("seccomp BPF export failed")
        os.lseek(fd, 0, os.SEEK_SET)
        return fd
    except Exception:
        os.close(fd)
        raise
    finally:
        lib.seccomp_release(context)


def text_bytes(data: bytes) -> str:
    try:
        return decode(data)[0]
    except ValueError:
        return data.decode("utf-8", errors="replace")


class BwrapBackend:
    def __init__(self):
        self.bwrap = shutil.which("bwrap")
        if not self.bwrap:
            raise SandboxError("bubblewrap is unavailable")
        if os.geteuid() == 0:
            raise SandboxError("grader must run as a non-root user")
        self.toolchain = subprocess.run(
            ["gcc", "--version"], capture_output=True, text=True, check=True
        ).stdout.splitlines()[0]

    def command(self, spec: RunSpec, fd: int) -> list[str]:
        cmd = [
            self.bwrap,
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--clearenv",
            "--cap-drop",
            "ALL",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/bin",
            "/bin",
            "--symlink",
            "usr/lib",
            "/lib",
        ]
        if Path("/usr/lib64").exists():
            cmd += ["--symlink", "usr/lib64", "/lib64"]
        cmd += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/etc"]
        if Path("/etc/ld.so.cache").exists():
            cmd += ["--ro-bind", "/etc/ld.so.cache", "/etc/ld.so.cache"]
        cmd += [
            "--bind",
            str(spec.work.resolve()),
            "/work",
            "--ro-bind",
            str(spec.teacher.resolve()),
            "/teacher",
            "--chdir",
            "/work",
            "--setenv",
            "PATH",
            "/usr/bin:/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--setenv",
            "HOME",
            "/tmp",
            "--seccomp",
            str(fd),
            "--",
            *spec.argv,
        ]
        return cmd

    def run(self, spec: RunSpec) -> RunResult:
        if spec.steps and spec.stdin is not None:
            raise ValueError("stdin and interactive steps are mutually exclusive")
        id = new_id("run")
        start = time.monotonic()
        fd = seccomp_fd(spec.compile)
        limits = spec.limits

        def constrain():
            resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds + 1))
            resource.setrlimit(resource.RLIMIT_AS, (limits.memory_mb * 1024**2,) * 2)
            resource.setrlimit(resource.RLIMIT_FSIZE, (limits.file_mb * 1024**2,) * 2)
            resource.setrlimit(resource.RLIMIT_NOFILE, (limits.open_files,) * 2)
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

        master = slave = None
        stdin_file = None
        process = None
        selector = selectors.DefaultSelector()
        events, output, errors = [], bytearray(), bytearray()
        timed_out = limited = interaction_error = False
        try:
            if spec.steps:
                master, slave = pty.openpty()
            if spec.stdin is not None:
                stdin_file = tempfile.TemporaryFile()
                stdin_file.write(spec.stdin)
                stdin_file.seek(0)
            process = subprocess.Popen(
                self.command(spec, fd),
                stdin=slave if slave is not None else stdin_file or subprocess.DEVNULL,
                stdout=slave if slave is not None else subprocess.PIPE,
                stderr=subprocess.PIPE,
                env={"PATH": "/usr/bin:/bin"},
                pass_fds=(fd,),
                preexec_fn=constrain,
                start_new_session=True,
            )
            if slave is not None:
                os.close(slave)
                slave = None
                os.set_blocking(master, False)
                selector.register(master, selectors.EVENT_READ, "stdout")
            else:
                os.set_blocking(process.stdout.fileno(), False)
                selector.register(process.stdout, selectors.EVENT_READ, "stdout")
            os.set_blocking(process.stderr.fileno(), False)
            selector.register(process.stderr, selectors.EVENT_READ, "stderr")
            index, last_output, step_started, eof_sent = 0, start, start, False
            step_buffer = bytearray()
            while selector.get_map() or process.poll() is None:
                current = time.monotonic()
                if current - start > limits.wall_seconds:
                    timed_out = True
                    break
                for key, _ in selector.select(0.05):
                    source_fd = key.fd
                    try:
                        chunk = os.read(source_fd, 16384)
                    except OSError as exc:
                        if exc.errno in {errno.EIO, errno.EBADF}:
                            chunk = b""
                        else:
                            raise
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    last_output = current
                    target = output if key.data == "stdout" else errors
                    room = limits.output_bytes - len(output) - len(errors)
                    target.extend(chunk[: max(room, 0)])
                    events.append(
                        {
                            "time": round(current - start, 3),
                            "direction": key.data,
                            "text": text_bytes(chunk[: max(room, 0)]),
                        }
                    )
                    step_buffer.extend(chunk[: max(room, 0)])
                    if len(chunk) > room:
                        limited = True
                        break
                if limited:
                    break
                if master is not None and process.poll() is None:
                    if index < len(spec.steps):
                        step = spec.steps[index]
                        try:
                            ready = (
                                bool(
                                    regex.search(step.expect, text_bytes(step_buffer), timeout=0.1)
                                )
                                if step.expect
                                else current - last_output > 0.15
                            )
                        except TimeoutError:
                            interaction_error = True
                            break
                        if ready:
                            value = (step.send + "\n").encode()
                            os.write(master, value)
                            events.append(
                                {
                                    "time": round(current - start, 3),
                                    "direction": "stdin",
                                    "text": step.send,
                                }
                            )
                            index += 1
                            step_started = current
                            step_buffer.clear()
                        elif current - step_started > step.timeout:
                            interaction_error = True
                            break
                    elif not eof_sent and current - last_output > 0.2:
                        os.write(master, b"\x04")
                        events.append(
                            {
                                "time": round(current - start, 3),
                                "direction": "stdin",
                                "text": "<EOF>",
                            }
                        )
                        eof_sent = True
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=2)
            code = process.returncode
            stderr = text_bytes(bytes(errors))
            infra = (
                "namespace/toolchain initialization failed"
                if "bwrap:" in stderr and code != 0
                else None
            )
            return RunResult(
                id=id,
                argv=spec.argv,
                exit_code=code if code >= 0 else None,
                signal=-code if code < 0 else None,
                timed_out=timed_out,
                output_limited=limited,
                interaction_error=interaction_error,
                infra_error=infra,
                stdout=text_bytes(bytes(output)),
                stderr=stderr,
                transcript=events,
                duration=time.monotonic() - start,
                limits=limits,
                toolchain=self.toolchain,
            )
        finally:
            if process and process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=2)
            selector.close()
            if stdin_file is not None:
                stdin_file.close()
            for descriptor in (master, slave, fd):
                if descriptor is not None:
                    os.close(descriptor)

    def probe(self, scratch: Path, teacher: Path) -> RunResult:
        return self.run(RunSpec(["/usr/bin/true"], scratch, teacher))
