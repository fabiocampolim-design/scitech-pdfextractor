# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Fail-closed Linux worker for untrusted TeX and Markdown compilation.

The host root, home directories, environment and network are not inherited.
System runtime files and explicitly selected executables are read-only; the
fresh job directory is the only writable host mount. No unsafe fallback exists.
"""
from __future__ import annotations

import math
import errno
import os
import selectors
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Sequence


class IsolationUnavailable(RuntimeError):
    """The requested command could not start inside the required isolation."""


class WorkerLimitExceeded(RuntimeError):
    """A compiler exceeded a capture or writable-job budget."""


MAX_OUTPUT_BYTES = 1024 * 1024
MAX_JOB_BYTES = 128 * 1024 * 1024
MAX_JOB_ENTRIES = 8192
MAX_ADDRESS_SPACE = 2 * 1024 * 1024 * 1024
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_CPU_SECONDS = 120
MAX_PROCESSES = 256

# A trusted isolated-mode launcher sets inherited limits before execing bwrap.
# Unlike preexec_fn, it can be launched safely by a threaded reader process.
_LIMIT_LAUNCHER = """import os, resource, signal, sys
for kind, value in zip((resource.RLIMIT_AS, resource.RLIMIT_FSIZE, resource.RLIMIT_CPU), sys.argv[1:4]):
    value = int(value)
    hard = resource.getrlimit(kind)[1]
    if hard != resource.RLIM_INFINITY:
        value = min(value, hard)
    resource.setrlimit(kind, (value, value))
for sig in (signal.SIGXFSZ, signal.SIGPIPE):
    signal.signal(sig, signal.SIG_DFL)
os.execv(sys.argv[4], sys.argv[4:])
"""


def _check_job_budget(job: Path) -> None:
    """Bound aggregate files and traversal work without following symlinks."""
    total, entries = 0, 0
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def visit(descriptor, depth):
        nonlocal total, entries
        if depth > 32:
            raise WorkerLimitExceeded("Isolated worker exceeded its job directory-depth budget.")
        with os.scandir(descriptor) as directory:
            for entry in directory:
                entries += 1
                if entries > MAX_JOB_ENTRIES:
                    raise WorkerLimitExceeded("Isolated worker exceeded its job entry budget.")
                try:
                    info = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue  # A compiler may atomically replace temporary files.
                if stat.S_ISDIR(info.st_mode):
                    try:
                        child = os.open(entry.name, flags, dir_fd=descriptor)
                    except OSError as exc:
                        if exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
                            continue
                        raise
                    try:
                        visit(child, depth + 1)
                    finally:
                        os.close(child)
                else:
                    total += max(info.st_size, info.st_blocks * 512)
                if total > MAX_JOB_BYTES:
                    raise WorkerLimitExceeded("Isolated worker exceeded its job byte budget.")

    try:
        descriptor = os.open(job, flags)
        try:
            visit(descriptor, 0)
        finally:
            os.close(descriptor)
    except OSError as exc:
        raise WorkerLimitExceeded("Could not verify the isolated worker job budget.") from exc


def _run_bounded(args, job, timeout):
    """Drain both pipes with one byte budget and monitor the writable mount."""
    _check_job_budget(job)
    output = {"stdout": bytearray(), "stderr": bytearray()}
    count = 0
    deadline = time.monotonic() + timeout
    try:
        process = subprocess.Popen(args, cwd=job, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True,
                                   env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    except OSError as exc:
        raise IsolationUnavailable("Could not start Linux bubblewrap isolation.") from exc
    with process:
        with selectors.DefaultSelector() as selector:
            for name in output:
                pipe = getattr(process, name)
                os.set_blocking(pipe.fileno(), False)
                selector.register(pipe, selectors.EVENT_READ, name)
            try:
                while process.poll() is None or selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(args, timeout, bytes(output["stdout"]),
                                                        bytes(output["stderr"]))
                    for key, _ in selector.select(min(0.025, remaining)):
                        chunk = os.read(key.fd, min(65536, MAX_OUTPUT_BYTES - count + 1))
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        if count + len(chunk) > MAX_OUTPUT_BYTES:
                            raise WorkerLimitExceeded("Isolated worker exceeded its output capture budget.")
                        output[key.data].extend(chunk)
                        count += len(chunk)
                    _check_job_budget(job)
                _check_job_budget(job)
            except BaseException:
                if process.poll() is None:
                    process.kill()
                process.wait()
                raise
        return subprocess.CompletedProcess(args, process.returncode,
                                           output["stdout"].decode("utf-8", errors="replace"),
                                           output["stderr"].decode("utf-8", errors="replace"))


# TeX Live uses distribution formats under /var/lib/texmf on some systems;
# libpaper's public paper-size definitions are needed by XeTeX's PDF driver.
# Bind these public runtime/configuration locations individually, never /etc,
# /var, /home, /run or the host temporary directory.
RUNTIME_PATHS = ("/usr", "/bin", "/lib", "/lib64", "/etc/fonts", "/etc/texmf",
                 "/var/lib/texmf", "/var/cache/fontconfig", "/etc/paperspecs")


def run_isolated(command: Sequence[str], job: Path, timeout: float, *,
                 executables: Sequence[str] = ()) -> subprocess.CompletedProcess:
    """Run a selected tool with arguments relative to /job, retaining deadlines.

    Additional executables (such as Pandoc's xelatex) are available on PATH.
    Only each executable file is added; its host directory is never exposed.
    Non-system installations needing other private runtime paths fail closed.
    Per-process address-space, CPU and file limits and a per-user process-count
    ceiling are inherited by descendants. Pipe
    capture and aggregate job bytes/entries are checked while the worker runs.
    """
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("An isolated worker timeout must be finite and positive.")
    bwrap = shutil.which("bwrap") if sys.platform == "linux" else None
    if not bwrap:
        raise IsolationUnavailable("Linux bubblewrap isolation is unavailable (bwrap not found).")
    if not command:
        raise ValueError("An isolated worker command is required.")
    job = job.resolve(strict=True)
    if not job.is_dir():
        raise ValueError("The isolated worker job must be a directory.")
    for directory in (".home", "tmp", ".cache", ".texmf-var", ".texmf-config"):
        path = job / directory
        # A supplied symlink must not turn preparation into a host write.
        if path.is_symlink():
            raise IsolationUnavailable(f"Unsafe worker directory: {directory}")
        path.mkdir(exist_ok=True)

    args = [bwrap, "--unshare-all", "--unshare-user", "--disable-userns", "--die-with-parent", "--new-session",
            "--cap-drop", "ALL", "--clearenv"]
    for directory in RUNTIME_PATHS:
        if Path(directory).exists():
            args.extend(("--ro-bind", directory, directory))
    args.extend(("--proc", "/proc", "--remount-ro", "/proc",
                 "--dev", "/dev", "--remount-ro", "/dev", "--dir", "/runtime"))

    targets, locations = {}, {}
    search_path = ["/runtime"]
    for executable in (command[0], *executables, "prlimit"):
        found = shutil.which(str(executable))
        if not found:
            raise IsolationUnavailable(f"Isolated executable not found: {executable}")
        source = Path(found).resolve(strict=True)
        invoked = Path(found).absolute()
        name = Path(executable).name
        if name in targets and targets[name] != source:
            raise IsolationUnavailable(f"Conflicting isolated executable: {name}")
        if name not in targets:
            # TeX Live derives resource paths from its executable location.
            # Preserve that location when both the path and its symlink target
            # already belong to the public read-only runtime.
            public = any(invoked.is_relative_to(root) and source.is_relative_to(Path(root).resolve())
                         for root in RUNTIME_PATHS[:4])
            target = str(invoked) if public else f"/runtime/{name}"
            if public:
                search_path.append(str(invoked.parent))
            else:
                args.extend(("--ro-bind", str(source), target))
            targets[name], locations[name] = source, target

    args.extend(("--bind", str(job), "/job", "--symlink", "/job/tmp", "/tmp",
                 "--chdir", "/job", "--remount-ro", "/"))
    environment = {
        "PATH": ":".join(dict.fromkeys([*search_path, "/usr/bin", "/bin"])),
        "LANG": "C.UTF-8", "HOME": "/job/.home",
        # TeX's paranoid file policy rejects dot-directory components in the
        # absolute input paths Pandoc creates beneath its temporary directory.
        "TMPDIR": "/job/tmp", "XDG_CACHE_HOME": "/job/.cache",
        "TEXMFHOME": "/job/.home/texmf", "TEXMFVAR": "/job/.texmf-var",
        "TEXMFCONFIG": "/job/.texmf-config", "openin_any": "p", "openout_any": "p",
        "shell_escape": "f",
    }
    for key, value in environment.items():
        args.extend(("--setenv", key, value))
    # Apply the process-count ceiling after entering the user namespace. A
    # host-side limit would count unrelated desktop threads and prevent startup.
    import resource
    inherited_hard = resource.getrlimit(resource.RLIMIT_NPROC)[1]
    process_limit = MAX_PROCESSES if inherited_hard == resource.RLIM_INFINITY else min(MAX_PROCESSES, inherited_hard)
    args.extend(("--", locations["prlimit"], f"--nproc={process_limit}:{process_limit}", "--",
                 locations[Path(command[0]).name], *map(str, command[1:])))
    args = [sys.executable, "-I", "-c", _LIMIT_LAUNCHER, str(MAX_ADDRESS_SPACE), str(MAX_FILE_BYTES),
            str(min(MAX_CPU_SECONDS, math.ceil(timeout))), *args]
    try:
        result = _run_bounded(args, job, timeout)
    except subprocess.TimeoutExpired as exc:
        raise subprocess.TimeoutExpired(list(command), timeout, exc.output, exc.stderr) from None
    if result.returncode and result.stderr.lstrip().startswith("bwrap:"):
        raise IsolationUnavailable("Linux bubblewrap isolation unavailable: " + result.stderr[-2000:].strip())
    return result
