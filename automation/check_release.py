"""Release/update verification helpers used by automation/controller.py.

Every subcommand exits non-zero with a short diagnostic when a check fails.
The module uses only the Python standard library; `python -m build` is invoked
as a subprocess for packaging checks and release assets.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRET_PATTERNS = (
    re.compile(rb"gh[pousr]_[A-Za-z0-9]{25,}"),
    re.compile(rb"github_pat_[A-Za-z0-9_]{40,}"),
    re.compile(rb"-----BEGIN (?:OPENSSH |RSA |EC |DSA )?PRIVATE KEY-----"),
)
FORBIDDEN_NAMES = re.compile(r"(?:^|/)(?:\.env(?:\..*)?|id_rsa|id_ed25519|[^/]+\.(?:pem|key|pfx|p12))$", re.IGNORECASE)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


class CheckError(Exception):
    pass


def clean_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith("FIXTURE_DOCTOR_")}
    env.pop("PYTHONPATH", None)
    env["PYTHONUTF8"] = "1"
    return env


def run(command: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None,
        timeout: int = 900) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=cwd, env=env or clean_env(), capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=timeout,
                            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        if len(detail) > 1600:
            detail = "..." + detail[-1600:]
        raise CheckError(f"Command failed (exit {result.returncode}): {' '.join(command[:6])}\n{detail}")
    return result


def source_version() -> str:
    text = (ROOT / "src" / "fixture_doctor" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise CheckError("src/fixture_doctor/__init__.py has no __version__ assignment.")
    return match.group(1)


def check_version(expected: str) -> str:
    if not re.fullmatch(r"\d+\.\d+\.\d+", expected):
        raise CheckError(f"Invalid expected version: {expected!r}")
    actual = source_version()
    if actual != expected:
        raise CheckError(f"Package version is {actual}, expected {expected}.")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    headings = re.findall(r"^##\s+(\S+)\s*$", changelog, re.MULTILINE)
    if not headings or headings[0] != expected:
        raise CheckError(f"CHANGELOG.md top version is {headings[0] if headings else 'missing'}, expected {expected}.")
    if headings.count(expected) != 1:
        raise CheckError(f"CHANGELOG.md must contain exactly one {expected} section.")
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    first = next((line.strip() for line in notes.splitlines() if line.strip()), "")
    if first != f"# Fixture Doctor v{expected}":
        raise CheckError(f"RELEASE_NOTES.md title is {first!r}, expected '# Fixture Doctor v{expected}'.")
    bullets = [line.strip() for line in notes.splitlines() if line.strip().startswith("- ")]
    if not bullets:
        raise CheckError("RELEASE_NOTES.md needs at least one bullet describing the update.")
    return f"VERSION_OK {expected}"


def artifacts(out: Path, version: str) -> tuple[Path, Path]:
    out = out.resolve()
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="fixture-doctor-build-") as directory:
        work = Path(directory)
        env = clean_env()
        has_build = subprocess.run(
            [sys.executable, "-m", "build", "--version"], cwd=work, env=env,
            capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        ).returncode == 0
        if not has_build:
            tool = work / "build-tool"
            run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                 "--quiet", "--target", str(tool), "build"], cwd=work, env=env, timeout=600)
            env["PYTHONPATH"] = str(tool)
        # Run from a temporary directory so a repository `build/` folder cannot
        # shadow the installed `build` package that produces release assets.
        run([sys.executable, "-m", "build", "--sdist", "--wheel", "--outdir", str(out), str(ROOT)],
            cwd=work, env=env)
    wheels = sorted(out.glob("fixture_doctor-*.whl"))
    sdists = sorted(out.glob("fixture_doctor-*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        raise CheckError(f"Expected exactly one wheel and one sdist in {out}.")
    if wheels[0].name != f"fixture_doctor-{version}-py3-none-any.whl":
        raise CheckError(f"Unexpected wheel name: {wheels[0].name}")
    if sdists[0].name != f"fixture_doctor-{version}.tar.gz":
        raise CheckError(f"Unexpected sdist name: {sdists[0].name}")
    with zipfile.ZipFile(wheels[0]) as archive:
        metas = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
        if len(metas) != 1:
            raise CheckError("Wheel does not contain exactly one METADATA file.")
        meta = archive.read(metas[0]).decode("utf-8", errors="replace")
        if f"\nVersion: {version}\n" not in "\n" + meta.replace("\r\n", "\n"):
            raise CheckError("Wheel METADATA version does not match.")
    with tarfile.open(sdists[0], "r:gz") as archive:
        members = [item for item in archive.getmembers()
                   if re.fullmatch(r"[^/]+/PKG-INFO", item.name)]
        if len(members) != 1 or not members[0].isfile() or members[0].size > 512000:
            raise CheckError("Sdist does not contain exactly one regular PKG-INFO file.")
        extracted = archive.extractfile(members[0])
        assert extracted is not None
        pkg_info = extracted.read().decode("utf-8", errors="replace")
        if f"\nVersion: {version}\n" not in "\n" + pkg_info.replace("\r\n", "\n"):
            raise CheckError("Sdist PKG-INFO version does not match.")
    return wheels[0], sdists[0]


def check_build() -> str:
    version = source_version()
    out = ROOT / "build" / "verify-artifacts"
    wheels, sdists = artifacts(out, version)
    return f"BUILD_OK {wheels.name} {sdists.name}"


def check_install(version: str) -> str:
    out = ROOT / "build" / "verify-artifacts"
    wheels = sorted(out.glob(f"fixture_doctor-{version}-*.whl"))
    if len(wheels) != 1:
        raise CheckError("Run the build check before the clean-install check; expected one wheel.")
    with tempfile.TemporaryDirectory(prefix="fixture-doctor-clean-") as directory:
        work = Path(directory)
        venv = work / "venv"
        run([sys.executable, "-m", "venv", str(venv)])
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        env = clean_env()
        env["PYTHONNOUSERSITE"] = "1"
        run([str(python), "-m", "pip", "install", "--no-deps", "--disable-pip-version-check",
             str(wheels[0])], cwd=work, env=env)
        result = run([str(python), "-m", "fixture_doctor.cli", "--version"], cwd=work, env=env)
        if version not in (result.stdout + result.stderr):
            raise CheckError(f"Installed CLI did not report version {version}: {result.stdout.strip()!r}")
        run([str(python), "-m", "fixture_doctor.cli", "check", str(ROOT / "examples" / "pass")], cwd=work, env=env)
        result = subprocess.run([str(python), "-m", "fixture_doctor.cli", "check", str(ROOT / "examples" / "fail"),
                                 "--format", "json"], cwd=work, env=env, capture_output=True, text=True,
                                timeout=120, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        if result.returncode != 1:
            raise CheckError("Installed CLI check examples/fail did not exit 1.")
        report = json.loads(result.stdout)
        if report.get("status") != "FAIL" or report.get("tool_version") != version:
            raise CheckError("Installed CLI JSON report is inconsistent.")
    return f"CLEAN_INSTALL_OK {version}"


def check_smoke(version: str) -> str:
    env = clean_env()
    env["PYTHONPATH"] = str(ROOT / "src")
    base = [sys.executable, "-m", "fixture_doctor.cli"]
    result = run([*base, "--version"], env=env)
    if version not in (result.stdout + result.stderr):
        raise CheckError("CLI --version did not report the expected version.")
    run([*base, "--help"], env=env)
    run([*base, "check", str(ROOT / "examples" / "pass")], env=env)
    result = subprocess.run([*base, "check", str(ROOT / "examples" / "fail"), "--format", "json"],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=120,
                            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if result.returncode != 1:
        raise CheckError("CLI check examples/fail did not exit 1.")
    report = json.loads(result.stdout)
    if report.get("schema_version") != 4 or report.get("status") != "FAIL" or report.get("tool_version") != version:
        raise CheckError("CLI smoke JSON report is inconsistent.")
    return f"CLI_SMOKE_OK {version}"


def changed_files() -> list[Path]:
    result = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "-z"], capture_output=True,
                            timeout=60, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if result.returncode != 0:
        raise CheckError("Could not inspect git status for secret scanning.")
    entries = result.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    paths: list[Path] = []
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if not entry:
            continue
        status = entry[:2]
        name = entry[3:]
        if status[0] in "RC":
            index += 1
        paths.append(ROOT / name)
    return paths


def check_secrets() -> str:
    hits: list[str] = []
    scanned = 0
    for path in changed_files():
        if not path.exists() or path.is_dir():
            continue
        relative = path.relative_to(ROOT).as_posix()
        if relative in {"automation/audit.log"} or relative.startswith("automation/runs/"):
            continue
        if FORBIDDEN_NAMES.search(relative):
            hits.append(f"{relative}: forbidden credential filename")
            continue
        data = path.read_bytes()
        if b"\0" in data[:4096]:
            continue
        scanned += 1
        for pattern in SECRET_PATTERNS:
            if pattern.search(data):
                hits.append(f"{relative}: credential-like pattern")
                break
    if hits:
        raise CheckError("Secret scan failed:\n" + "\n".join(hits))
    return f"SECRET_SCAN_OK {scanned} changed file(s)"


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build_release_assets(version: str, commit: str, out: Path) -> dict[str, object]:
    out = out.resolve()
    wheels, sdists = artifacts(out, version)
    source_zip = out / f"fixture-doctor-v{version}-source.zip"
    run(["git", "-C", str(ROOT), "archive", "--format=zip", f"--prefix=fixture-doctor-v{version}/",
         "-o", str(source_zip), commit])
    files = [wheels, sdists, source_zip]
    sums = out / "SHA256SUMS.txt"
    sums.write_text("".join(f"{sha256(path)}  {path.name}\n" for path in sorted(files, key=lambda p: p.name)),
                    encoding="utf-8", newline="\n")
    files.append(sums)
    return {"directory": str(out), "files": [str(path) for path in files],
            "names": [path.name for path in files], "sha256": {path.name: sha256(path) for path in files}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fixture Doctor release/update verification helper")
    commands = parser.add_subparsers(dest="command", required=True)
    version = commands.add_parser("version")
    version.add_argument("expected")
    commands.add_parser("build")
    install = commands.add_parser("install")
    install.add_argument("expected")
    smoke = commands.add_parser("smoke")
    smoke.add_argument("expected")
    commands.add_parser("secrets")
    release = commands.add_parser("release-assets")
    release.add_argument("version")
    release.add_argument("commit")
    release.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "version":
            message = check_version(args.expected)
        elif args.command == "build":
            message = check_build()
        elif args.command == "install":
            message = check_install(args.expected)
        elif args.command == "smoke":
            message = check_smoke(args.expected)
        elif args.command == "secrets":
            message = check_secrets()
        else:
            payload = build_release_assets(args.version, args.commit, args.out)
            print(json.dumps(payload, ensure_ascii=True, indent=2))
            return 0
    except (CheckError, OSError, ValueError, subprocess.TimeoutExpired, tarfile.TarError, zipfile.BadZipFile) as error:
        print(f"RELEASE_CHECK_ERROR  {error}", file=sys.stderr)
        return 2
    print(message)
    return 0


if __name__ == "__main__":
    sys.exit(main())
