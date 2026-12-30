import hashlib
import json
import math
import re
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path


def stop_process(process):
    if os.name == "nt":
        if process.poll() is not None:
            return
        command = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        try:
            subprocess.run([str(command), "/F", "/T", "/PID", str(process.pid)],
                           capture_output=True, timeout=5, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.kill()
    process.wait(timeout=5)


def run_desktop(args):
    result = {"schema_version": 1, "status": "ERROR", "reason": None, "exit_code": 2, "process_exit_code": None}
    steps = [value.partition("=") for value in getattr(args, "step", [])]
    if args.ready:
        steps.append(("ready", "=", args.ready))
    if (not steps or not math.isfinite(args.timeout) or args.timeout <= 0
            or len({label for label, _, _ in steps}) != len(steps)
            or any(not label.strip() or not separator or not value.strip() or "\r" in value or "\n" in value
                   for label, separator, value in steps)):
        return {**result, "reason": "invalid_readiness_or_timeout"}
    completed = []
    result["completed_steps"] = completed
    file = args.executable.resolve(strict=False)
    if not file.is_file():
        return {**result, "reason": "executable_missing"}
    expected = getattr(args, "sha256", None)
    if expected is not None and not re.fullmatch(r"[a-f0-9]{64}", expected):
        return {**result, "reason": "invalid_sha256"}
    try:
        with tempfile.TemporaryDirectory(prefix="fixture-doctor-desktop-") as directory:
            scratch = Path(directory)
            log = scratch / "desktop.log"
            work = scratch / "work"
            if args.bundle:
                bundle = args.bundle.resolve(strict=True)
                relative = file.relative_to(bundle)
                shutil.copytree(bundle, work)
                file = work / relative
            else:
                work.mkdir()
            if expected is not None:
                with file.open("rb") as content:
                    actual = hashlib.file_digest(content, "sha256").hexdigest()
                result["sha256"] = actual
                if actual != expected:
                    return {**result, "status": "FAIL", "reason": "digest_mismatch", "exit_code": 1}
            with log.open("wb") as stream, log.open("rb") as reader:
                process = subprocess.Popen([str(file), *args.argument], cwd=work,
                                           stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                                           start_new_session=os.name != "nt")
                deadline = time.monotonic() + args.timeout
                try:
                    pending = b""
                    while True:
                        block = reader.read(65536)
                        data = pending + block
                        portions = data.split(b"\n")
                        pending = portions.pop()
                        code = process.poll()
                        if code is not None and not block and pending:
                            portions.append(pending)
                            pending = b""
                        for line in portions:
                            label, _, expected = steps[len(completed)]
                            if line.rstrip(b"\r").decode("utf-8", errors="replace") == expected:
                                completed.append(label)
                                if len(completed) == len(steps):
                                    return {**result, "status": "PASS", "reason": "ready", "exit_code": 0}
                        if code is not None and not block:
                            return {**result, "status": "FAIL", "reason": "crash" if code else "exited_before_ready",
                                    "exit_code": 1, "process_exit_code": code}
                        if time.monotonic() >= deadline:
                            return {**result, "status": "FAIL", "reason": "timeout", "exit_code": 1}
                        if len(pending) > 65536:
                            pending = b""
                        if not block:
                            time.sleep(0.05)
                finally:
                    stop_process(process)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        return {**result, "reason": "execution_error", "detail": str(error)}


def add_command(commands):
    parser = commands.add_parser("test-desktop", help="Wait for a readiness line from a trusted desktop export")
    parser.add_argument("executable", type=Path)
    parser.add_argument("--bundle", type=Path, help="Copy this complete bundle and run its executable from the copy")
    parser.add_argument("--argument", action="append", default=[], help="Pass one program argument; use --argument=VALUE")
    parser.add_argument("--ready", help="Exact final readiness line emitted on stdout or stderr")
    parser.add_argument("--step", action="append", default=[], metavar="LABEL=LINE",
                        help="Require an exact output line before the next step (repeatable)")
    parser.add_argument("--sha256", help="Require the executable to match this SHA-256 before launch")
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--trusted", required=True, action="store_true")


def run_cli(args):
    report = run_desktop(args)
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return report["exit_code"]
