import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from fixture_doctor.clone import add_command, run_cli


SCENE = """[gd_scene load_steps=2 format=3]

[ext_resource type="Texture2D" path="res://assets/player.svg" id="1_player"]

[node name="Player" type="Sprite2D"]
texture = ExtResource("1_player")
"""
PROJECT = """config_version=5

[application]
config/name="Clone Verification Demo"
run/main_scene="res://main.tscn"

[rendering]
renderer/rendering_method="gl_compatibility"
"""
TEXTURE = '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="#3264a8"/></svg>\n'


def git(directory, *arguments):
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.check_output(
        ["git", "-c", "user.name=Fixture Doctor Demo", "-c", "user.email=demo@example.invalid",
         "-c", "commit.gpgSign=false", "-c", "tag.gpgSign=false", "-c", "core.autocrlf=false",
         *arguments],
        cwd=directory, env=env, encoding="utf-8", timeout=30,
    ).strip()


def create_demo(directory, project_dir="."):
    git(directory, "init", "-b", "main")
    project = directory / project_dir
    assets = project / "assets"
    assets.mkdir(parents=True)
    ignored = (assets / "player.svg").relative_to(directory).as_posix()
    (directory / ".gitignore").write_text(f"/{ignored}\n.godot/\n", encoding="utf-8")
    (project / "project.godot").write_text(PROJECT, encoding="utf-8")
    (project / "main.tscn").write_text(SCENE, encoding="utf-8")
    (assets / "player.svg").write_text(TEXTURE, encoding="utf-8")
    git(directory, "add", ".")
    git(directory, "commit", "-m", "Scene with author-only ignored texture")
    missing = git(directory, "rev-parse", "HEAD")
    git(directory, "tag", "-a", "missing", "-m", "Missing texture")
    git(directory, "add", "-f", "--", ignored)
    git(directory, "commit", "-m", "Track the texture")
    return missing, git(directory, "rev-parse", "HEAD")


def main():
    parser = argparse.ArgumentParser(description="Run the synthetic fresh-clone demo with local Git and Godot.")
    parser.add_argument("case", choices=("missing", "tracked"))
    parser.add_argument("--godot", help="Opt into Godot import and startup with this editor")
    parser.add_argument("--report", type=Path)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="fixture-doctor-demo-") as directory:
        missing, tracked = create_demo(Path(directory))
        root = argparse.ArgumentParser()
        add_command(root.add_subparsers())
        ref = missing if options.case == "missing" else tracked
        arguments = ["verify-clone", Path(directory).as_uri(), "--ref", ref]
        if options.godot:
            arguments.extend(("--godot", options.godot))
        if options.report is not None:
            arguments.extend(("--report", str(options.report)))
        return run_cli(root.parse_args(arguments), local_remote=Path(directory))


if __name__ == "__main__":
    sys.exit(main())
