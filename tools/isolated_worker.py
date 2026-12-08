# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Fail-closed Linux worker for untrusted TeX and Markdown compilation.

The host root, home directories, environment and network are not inherited.
System runtime files and explicitly selected executables are read-only; the
fresh job directory is the only writable host mount. No unsafe fallback exists.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Sequence


class IsolationUnavailable(RuntimeError):
    """The requested command could not start inside the required isolation."""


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
    """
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
    for executable in (command[0], *executables):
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
    args.extend(("--", locations[Path(command[0]).name], *map(str, command[1:])))
    try:
        result = subprocess.run(args, cwd=job, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, errors="replace", timeout=timeout, close_fds=True,
                                env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    except OSError as exc:
        raise IsolationUnavailable(f"Could not start Linux bubblewrap isolation: {exc}") from exc
    if result.returncode and result.stderr.lstrip().startswith("bwrap:"):
        raise IsolationUnavailable("Linux bubblewrap isolation unavailable: " + result.stderr[-2000:].strip())
    return result
