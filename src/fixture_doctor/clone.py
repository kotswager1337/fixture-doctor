import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from dataclasses import asdict
from pathlib import Path, PureWindowsPath

from . import __version__
from .git_tree import resolve_commit
from .scan import ESCAPES, quoted, redirected, scan, tokens


STAGES = ("clone", "submodules", "git_lfs", "resources", "engine", "import", "startup")
STATUS = {0: "PASS", 1: "FAIL", 2: "ERROR"}
GITHUB_URL = re.compile(r"https://github\.com/[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+")
ENGINE_ERROR = re.compile(
    r"^\s*(?:(?:SCRIPT|USER) )?(?:ERROR|FATAL|Parse Error)\s*:", re.IGNORECASE
)
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
FRAMES = 60


class VerificationError(Exception):
    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def add_command(commands):
    verify = commands.add_parser(
        "verify-clone",
        help="Verify a fresh clone of a public GitHub Godot 4 project",
        description="Clone and statically check a public GitHub Godot 4 project.",
        epilog="Import and startup can execute project code. Only use trusted commits. "
               "In CI use an isolated runner without secrets.",
    )
    verify.add_argument("repository", help="Public https://github.com/OWNER/REPO[.git] URL")
    verify.add_argument("--ref", help="Branch, tag or full commit ID (default: remote default branch)")
    verify.add_argument("--project-dir", default=".", help="Project directory inside the clone (default: .)")
    verify.add_argument("--run-godot", action="store_true", help="Opt into Godot import and startup for trusted code")
    verify.add_argument("--godot", help="Select an editor binary and opt into running trusted code")
    verify.add_argument("--report", type=Path, help="Write a JSON report to a new file")
    for option, default, description in (
        ("download", 300, "each Git stage (clone, submodules, Git LFS)"),
        ("import", 180, "headless import"),
        ("startup", 30, "headless startup"),
    ):
        verify.add_argument(f"--{option}-timeout", type=int, default=default, metavar="SECONDS",
                            help=f"Time limit for {description} (default: {default}s)")


def github_remote(url):
    if not GITHUB_URL.fullmatch(url):
        raise VerificationError("Use a public HTTPS repository URL on github.com.")
    name = url.rsplit("/", 1)[-1].removesuffix(".git")
    if name in {"", ".", ".."}:
        raise VerificationError("The GitHub repository name is invalid.")
    return url


def execute(command, cwd, timeout, *, env=None):
    if timeout <= 0:
        raise subprocess.TimeoutExpired(command, timeout)
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        with subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                              stdout=stdout, stderr=stderr, start_new_session=os.name != "nt") as process:
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired as error:
                if os.name == "nt":
                    try:
                        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
                        subprocess.run([taskkill, "/F", "/T", "/PID", str(process.pid)],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                else:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                process.kill()
                stdout.seek(0)
                stderr.seek(0)
                error.output = stdout.read()
                error.stderr = stderr.read()
                raise
        stdout.seek(0)
        stderr.seek(0)
        return subprocess.CompletedProcess(command, process.returncode, stdout.read(), stderr.read())


def decode(output):
    return output.decode("utf-8", errors="replace")


class GitStage:
    def __init__(self, seconds, stage, hooks, *, local):
        self.deadline = time.monotonic() + seconds
        self.stage = stage
        self.env = {
            key: value for key, value in os.environ.items()
            if not key.upper().startswith("GIT_")
        }
        self.env.update(GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_ALLOW_PROTOCOL="https:file" if local else "https")
        self.git = ["git", "-c", f"core.hooksPath={hooks}", "-c", "credential.helper=",
                    "-c", "lfs.basictransfersonly=true", "-c", "advice.detachedHead=false"]

    def run(self, cwd, *args, failure=None):
        result = execute([*self.git, *args], cwd, self.deadline - time.monotonic(), env=self.env)
        if result.returncode:
            self.stage["exit_code"] = result.returncode
            diagnostics = decode(result.stderr or result.stdout).strip()
            self.stage["diagnostics"] = diagnostics.splitlines()[-25:]
            raise VerificationError(failure or f"Git {args[0]} failed.")
        return result.stdout


def checkout(git, remote, ref, work, clone):
    if ref is not None and not re.fullmatch(r"[a-fA-F0-9]{40}", ref):
        git.run(work, "check-ref-format", "refs/heads/" + ref, failure="Invalid branch, tag or commit ID.")
    git.run(work, "clone", "--no-checkout", "--depth=1", "--no-tags", "--", remote, str(clone),
            failure="Repository clone failed.")
    target = "HEAD"
    if ref is not None:
        git.run(clone, "fetch", "--depth=1", "--no-tags", "origin", "--", ref,
                failure="Could not fetch the requested ref. Check the ref and download diagnostics.")
        target = "FETCH_HEAD"
    git.run(clone, "checkout", "--detach", target)
    return resolve_commit(git.run, clone, "HEAD")


def repositories(git, clone, verified):
    pending = [clone]
    while pending:
        root = pending.pop()
        yield root
        entries = git.run(root, "ls-files", "--stage", "-z")
        for entry in entries.split(b"\0"):
            if entry.startswith(b"160000 "):
                metadata, path = entry.split(b"\t", 1)
                expected = metadata.split()[1]
                submodule = root / os.fsdecode(path)
                actual = git.run(submodule, "rev-parse", "--verify", "HEAD").strip()
                if actual != expected:
                    raise VerificationError(f"Submodule {submodule.relative_to(clone)} is at the wrong commit.")
                verified.append({"path": submodule.relative_to(clone).as_posix(), "commit": actual.decode("ascii")})
                pending.append(submodule)


def hydrate_lfs(git, clone, roots, evidence):
    count = 0
    for root in roots:
        listing = git.run(root, "lfs", "ls-files", "--json", "--include=", "--exclude=", "HEAD",
                          failure=f"Could not list Git LFS files in {root.relative_to(clone)}. Install Git LFS.")
        try:
            files = json.loads(listing)["files"] or []
        except (ValueError, KeyError, TypeError) as error:
            raise VerificationError("Git LFS did not return a valid JSON listing.") from error
        observed = {"path": root.relative_to(clone).as_posix(), "pointers": len(files), "verified": 0}
        evidence.append(observed)
        if not files:
            continue
        git.run(root, "lfs", "install", "--local", "--skip-repo")
        git.run(root, "lfs", "pull", "--include=", "--exclude=", "origin",
                failure=f"Git LFS download or checkout failed in {root.relative_to(clone)}.")
        for item in files:
            path = root / item["name"]
            if redirected(path.lstat()) or not path.is_file():
                raise VerificationError(f"Git LFS did not materialize {path.relative_to(clone)}.")
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != item["oid"]:
                raise VerificationError(f"Git LFS content does not match the pointer for {path.relative_to(clone)}.")
            count += 1
            observed['verified'] += 1
    return count


def project_parts(value):
    path = PureWindowsPath(value)
    if path.anchor or ".." in path.parts or any(":" in part for part in path.parts):
        raise VerificationError("--project-dir must be a relative directory inside the clone.")
    if any(part.casefold() == ".git" for part in path.parts):
        raise VerificationError("--project-dir cannot select Git metadata.")
    return path.parts


def project_path(clone, parts):
    root = clone
    for part in parts:
        if not any(entry.name == part for entry in root.iterdir()):
            raise VerificationError(f"Project directory was not found with exact casing: {part}.")
        root = root / part
        if redirected(root.lstat()) or not root.is_dir():
            raise VerificationError("--project-dir must stay inside the clone and avoid redirected directories.")
    project = root / "project.godot"
    if not project.exists():
        raise VerificationError("The selected directory has no project.godot.", 1)
    if redirected(project.lstat()) or not stat.S_ISREG(project.lstat().st_mode):
        raise VerificationError("project.godot must be a regular file.", 1)
    return root


def engine_version(executable, cwd):
    godot = shutil.which(executable)
    if godot is None:
        raise VerificationError("Godot executable not found. Use --godot to select a Godot 4 editor binary.")
    godot = str(Path(godot).absolute())
    result = execute([godot, "--version"], cwd, 10)
    version = decode(result.stdout).strip()
    if result.returncode or not re.fullmatch(r"4\.\d+\.[\w.\-+]+", version):
        raise VerificationError("Could not read the version of a Godot 4 executable.")
    return godot, version


def engine_run(godot, root, stage, timeout, *options, budget=None):
    try:
        result = execute([godot, "--headless", "--path", str(root), *options], root,
                         timeout if budget is None else budget)
    except subprocess.TimeoutExpired as error:
        stage["diagnostics"] = engine_errors(error.stdout or b"", error.stderr or b"")
        raise VerificationError(f"Godot exceeded the {timeout}s time limit.", 1) from error
    stage["exit_code"] = result.returncode
    errors = engine_errors(result.stdout, result.stderr)
    stage["diagnostics"] = errors
    if errors or result.returncode:
        if not errors:
            stage["diagnostics"] = decode(result.stderr or result.stdout).splitlines()[-25:]
        raise VerificationError("Godot reported errors or exited unsuccessfully.", 1)
    return ANSI.sub("", decode(result.stdout) + "\n" + decode(result.stderr))


def engine_errors(stdout, stderr):
    log = ANSI.sub("", decode(stdout) + "\n" + decode(stderr))
    return [line.strip() for line in log.splitlines() if ENGINE_ERROR.match(line)]


def main_scene(project):
    section = None
    for line in (project / "project.godot").read_text(encoding="utf-8-sig").splitlines():
        parts = tokens(line)
        if parts[:1] == ["["]:
            section = parts[1] if len(parts) == 3 else None
        if section == "application" and parts[:2] == ["run/main_scene", "="]:
            if len(parts) == 3 and quoted(parts[2]):
                return re.sub(r"\\(.)", lambda match: ESCAPES.get(match[1], match[0]), parts[2][1:-1])
    raise VerificationError("No default scene is configured in project.godot.", 1)


def check_startup(godot, root, stage, timeout):
    scene = main_scene(root)
    stage["main_scene"] = scene
    deadline = time.monotonic() + timeout
    if scene.startswith("uid://"):
        # Ask the engine that imported the project to resolve its own UID cache.
        with tempfile.TemporaryDirectory(prefix="fixture-doctor-uid-") as directory:
            probe = Path(directory) / "resolve.gd"
            probe.write_text(
                "extends SceneTree\n"
                "func _initialize():\n"
                "\tvar id = ResourceUID.text_to_id(OS.get_cmdline_user_args()[0])\n"
                '\tif ResourceUID.has_id(id):\n'
                '\t\tprint("Fixture Doctor scene: " + ResourceUID.get_id_path(id))\n'
                "\tquit()\n",
                encoding="utf-8",
            )
            resolution = {}
            try:
                output = engine_run(godot, root, resolution, timeout, "--script", str(probe), "--", scene)
            finally:
                stage["uid_resolution"] = resolution
        prefix = "Fixture Doctor scene: "
        scene = next((line[len(prefix):] for line in output.splitlines() if line.startswith(prefix)), "")
        if not scene.startswith("res://"):
            raise VerificationError("Godot could not resolve the startup scene UID.", 1)
        stage["resolved_main_scene"] = scene
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise VerificationError(f"Godot exceeded the {timeout}s startup time limit.", 1)
    output = engine_run(godot, root, stage, timeout, "--verbose", "--quit-after", str(FRAMES),
                        budget=remaining)
    if f"Loading resource: {scene}" not in output.splitlines():
        raise VerificationError("Godot did not log loading the configured startup scene.", 1)


def verify(args, *, local_remote=None):
    """Run the same pipeline for GitHub and for injected local remotes in tests."""
    stages = {name: {"status": "SKIPPED"} for name in STAGES}
    run_engine = args.run_godot or args.godot is not None
    report = {
        "schema_version": 4, "tool_version": __version__, "repository": args.repository,
        "requested_ref": args.ref, "commit": None, "project_dir": args.project_dir,
        "godot_version": None, "mode": "godot" if run_engine else "static", "startup_frame_limit": FRAMES, "stages": stages,
        "status": "ERROR", "exit_code": 2, "reason": None,
    }
    name = "clone"
    try:
        remote = local_remote.resolve().as_uri() if local_remote is not None else github_remote(args.repository)
        parts = project_parts(args.project_dir)
        report["project_dir"] = "/".join(parts) or "."
        if min(args.download_timeout, args.import_timeout, args.startup_timeout) <= 0:
            raise VerificationError("Timeouts must be positive integers.")
        with tempfile.TemporaryDirectory(prefix="fixture-doctor-") as directory:
            work = Path(directory).resolve()
            clone = work / "clone"
            hooks = work / "empty-hooks"
            hooks.mkdir()

            def git_stage():
                return GitStage(args.download_timeout, stages[name], hooks, local=local_remote is not None)

            report["commit"] = checkout(git_stage(), remote, args.ref, work, clone)
            stages[name]["status"] = "PASS"

            name = "submodules"
            git = git_stage()
            git.run(clone, "submodule", "update", "--init", "--recursive", "--checkout",
                    failure="Could not download and check out the recorded submodule commits.")
            stages[name]["verified"] = []
            roots = list(repositories(git, clone, stages[name]["verified"]))
            stages[name].update(status="PASS", count=len(roots) - 1)

            name = "git_lfs"
            stages[name]["repositories"] = []
            stages[name]["files_materialized"] = hydrate_lfs(git_stage(), clone, roots, stages[name]["repositories"])
            stages[name]["status"] = "PASS"

            name = "resources"
            root = project_path(clone, parts)
            result = scan(root)
            stages[name].update(files_scanned=result.files_scanned, references_checked=result.references_checked,
                                findings=[asdict(item) for item in result.findings], uid_checks=result.uid_checks)
            if result.exit_code:
                raise VerificationError("Static resource analysis found problems or could not complete.",
                                        result.exit_code)
            stages[name]["status"] = "PASS"

            if run_engine:
                name = "engine"
                godot, report["godot_version"] = engine_version(args.godot or "godot", work)
                stages[name].update(status="PASS", executable=Path(godot).name)

                name = "import"
                engine_run(godot, root, stages[name], args.import_timeout, "--import")
                stages[name]["status"] = "PASS"

                name = "startup"
                check_startup(godot, root, stages[name], args.startup_timeout)
                stages[name]["status"] = "PASS"
            else:
                for stage in ("engine", "import", "startup"):
                    stages[stage]["reason"] = "Godot execution was not requested."
            name = None
        report.update(status="PASS", exit_code=0)
    except (VerificationError, OSError, subprocess.TimeoutExpired) as error:
        code = error.code if isinstance(error, VerificationError) else 2
        reason = str(error)
        if isinstance(error, subprocess.TimeoutExpired):
            reason = ("Godot version detection exceeded 10s." if name == "engine"
                      else f"Git {name} exceeded the {args.download_timeout}s time limit.")
        if name is not None:
            stages[name].update(status=STATUS[code], reason=reason)
        report.update(status=STATUS[code], exit_code=code, reason=reason, failed_stage=name)
    for stage in stages.values():
        stage["executed"] = stage["status"] != "SKIPPED"
    return report


def run_cli(args, *, local_remote=None):
    report = verify(args, local_remote=local_remote)
    if args.report is not None:
        try:
            if os.name == "nt" and ":" in args.report.name:
                raise ValueError("Choose a regular file without an alternate data stream.")
            args.report.parent.mkdir(parents=True, exist_ok=True)
            with args.report.open("x", encoding="utf-8", newline="\n") as stream:
                json.dump(report, stream, ensure_ascii=True, indent=2)
                stream.write("\n")
        except (OSError, ValueError) as error:
            report.update(status="ERROR", exit_code=2, reason=f"Could not write JSON report: {error}")
    print(f"Repository {report['repository']} | commit {report['commit'] or '(unresolved)'} | "
          f"project {report['project_dir']} | mode {report['mode']} | Godot {report['godot_version'] or '(not detected)'}")
    for name, stage in report["stages"].items():
        exit_code = f" (exit {stage['exit_code']})" if "exit_code" in stage else ""
        detail = f" | {stage['reason']}" if "reason" in stage else ""
        print(f"{name}: {stage['status']}{exit_code}{detail}")
        for item in stage.get("findings", []):
            if item["severity"] != "scope":
                print(f"  {item['code']} {item['source']}:{item['line']} {item['reference']} | {item['hint']}")
        for line in stage.get("diagnostics", []):
            print(f"  {line}")
    print(report["status"] + (f"  {report['reason']}" if report["reason"] else ""))
    return report["exit_code"]
