import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from review_demo import create_demo


def inspect_command(command, expected):
    result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", timeout=240, check=False)
    if result.returncode != expected:
        raise RuntimeError(f"Expected exit {expected}, got {result.returncode}: {result.stdout} {result.stderr}")
    return result.stdout


def run_pr(cli, directory, *, onboarding=False, pin=None):
    repository = directory / ("onboarding" if onboarding else "review")
    repository.mkdir()
    project, base, rejected, repaired = create_demo(repository)
    relative = project.relative_to(repository).as_posix()
    if onboarding:
        patch = inspect_command([cli, "init-ci", str(repository), "--project", relative,
                                 "--tool-commit", pin, "--write-config"], 0)
        workflow = repository / "review.patch"
        workflow.write_bytes(patch.encode("utf-8"))
        inspect_command(["git", "-C", str(repository), "apply", "--check", str(workflow)], 0)
        assert not (repository / ".github/workflows/review-pr.yml").exists()
    for commit, expected in ((rejected, 1), (repaired, 0)):
        result = inspect_command([cli, "ci-profile", "pr", str(project), "--base", base, "--head", commit], expected)
        report = json.loads(result)["stages"]["review"]["report"]
        assert report["base_commit"] == base and report["head_commit"] == commit
        if expected:
            assert report["counts"]["new"] == 1
            assert any(chain[0]["source"] == "scenes/hospital.tscn"
                       for impact in report["impact"] for chain in impact["scenes"])
        (directory / f"{repository.name}-{commit[:8]}.json").write_text(result, encoding="utf-8")


def run_export(cli, directory, godot, project=None):
    if project is None:
        project = directory / "export-demo"
        shutil.copytree(Path(__file__).with_name("export_demo"), project)
    editor = inspect_command([godot, "--headless", "--path", str(project), "--editor", "--import"], 0)
    assert "ERROR:" not in editor
    started = inspect_command([godot, "--headless", "--path", str(project), "--quit-after", "5"], 0)
    assert "FIXTURE_DOCTOR_READY" in started
    commit_args = []
    if (project / ".git").is_dir():
        from clone_demo import git

        commit_args = ["--source-commit", git(project, "rev-parse", "HEAD")]
    for preset, expected in (("Desktop", 0), ("Broken", 1)):
        bundle = directory / f"bundle-{preset}"
        exported = inspect_command([cli, "build-export", str(project), "--godot", godot, "--preset", preset,
                                    "--mode", "debug", "--entry", "game.exe", "--output", str(bundle), "--trusted",
                                    *commit_args], 0)
        build = json.loads(exported)
        assert build["status"] == "PASS"
        (directory / f"export-{preset}.json").write_text(exported, encoding="utf-8")
        probe = inspect_command([cli, "test-desktop", str(bundle / "game.exe"), "--trusted",
                                 "--argument=--headless", "--ready", "FIXTURE_DOCTOR_READY"], expected)
        launched = json.loads(probe)
        assert launched["reason"] == ("ready" if expected == 0 else "crash")
        assert ("ready" in launched["completed_steps"]) == (expected == 0)
        (directory / f"startup-{preset}.json").write_text(probe, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Run Fixture Doctor's three independent synthetic pilot demos.")
    parser.add_argument("demo", choices=("pr", "export", "onboarding", "all"))
    parser.add_argument("--cli", default="fixture-doctor")
    parser.add_argument("--godot", help="Trusted Godot editor, needed for export and all")
    parser.add_argument("--tool-commit", default="3a8c5be600fdf4cb6c9cb192b8064a6c90e6c54c")
    parser.add_argument("--reports", type=Path)
    args = parser.parse_args()
    if args.demo in {"export", "all"} and not args.godot:
        parser.error("Select an editor and its matching Windows Desktop export template with --godot.")
    with tempfile.TemporaryDirectory(prefix="fixture-doctor-pilot-") as directory:
        root = Path(directory)
        if args.demo in {"pr", "all"}:
            run_pr(args.cli, root)
        if args.demo in {"export", "all"}:
            run_export(args.cli, root, args.godot)
        if args.demo in {"onboarding", "all"}:
            run_pr(args.cli, root, onboarding=True, pin=args.tool_commit)
        if args.reports is not None:
            args.reports.mkdir(parents=True, exist_ok=False)
            for report in root.glob("*.json"):
                shutil.copyfile(report, args.reports / report.name)
    print(f"Pilot demo {args.demo} passed.")


if __name__ == "__main__":
    main()
