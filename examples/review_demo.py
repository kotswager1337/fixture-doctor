import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from clone_demo import TEXTURE, git


def scene(resource):
    return ('[gd_scene load_steps=2 format=3]\n\n'
            f'[ext_resource type="Texture2D" path="{resource}" id="1_texture"]\n\n'
            '[node name="Demo" type="Sprite2D"]\ntexture = ExtResource("1_texture")\n')


def create_demo(repository):
    git(repository, "init", "-b", "main")
    project = repository / "examples/platformer"
    (project / "scenes").mkdir(parents=True)
    (project / "assets").mkdir()
    (project / "project.godot").write_text(
        'config_version=5\n\n[application]\nrun/main_scene="res://scenes/hospital.tscn"\n',
        encoding="utf-8",
    )
    (project / "scenes/laboratory.tscn").write_text(scene("res://assets/legacy.svg"), encoding="utf-8")
    (project / "scenes/hospital.tscn").write_text(scene("res://assets/hospital_wall.svg"), encoding="utf-8")
    texture = project / "assets/hospital_wall.svg"
    texture.write_text(TEXTURE, encoding="utf-8")
    git(repository, "add", ".")
    git(repository, "commit", "-m", "Record project with legacy missing texture")
    base = git(repository, "rev-parse", "HEAD")
    git(repository, "switch", "-c", "pr")
    legacy = project / "scenes/laboratory.tscn"
    legacy.write_text("; Comment shifts the diagnostic\n\n" + legacy.read_text(encoding="utf-8"), encoding="utf-8")
    texture.unlink()
    git(repository, "commit", "-am", "Move existing diagnostic and remove a shared asset")
    git(repository, "switch", "main")
    git(repository, "merge", "--no-ff", "pr", "-m", "Synthetic PR test merge")
    fail = git(repository, "rev-parse", "HEAD")
    texture.parent.mkdir(exist_ok=True)
    texture.write_text(TEXTURE, encoding="utf-8")
    git(repository, "add", ".")
    git(repository, "commit", "-m", "Restore the missing texture")
    return project, base, fail, git(repository, "rev-parse", "HEAD")


def main():
    parser = argparse.ArgumentParser(description="Run review-pr against a synthetic local Git repository.")
    parser.add_argument("case", choices=("fail", "pass"))
    parser.add_argument("--cli", default="fixture-doctor", help="Path to installed Fixture Doctor")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--format", choices=("text", "github"), default="text")
    args = parser.parse_args()
    cli = shutil.which(args.cli)
    if cli is None:
        parser.error("Install Fixture Doctor or use --cli to select the executable.")
    with tempfile.TemporaryDirectory(prefix="fixture-doctor-review-demo-") as directory:
        project, base, fail, passed = create_demo(Path(directory))
        head = fail if args.case == "fail" else passed
        cmd = [cli, "review-pr", str(project), "--base", base, "--head", head, "--format", args.format]
        if args.report is not None:
            cmd.extend(("--report", str(args.report.absolute())))
        return subprocess.run(cmd, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
