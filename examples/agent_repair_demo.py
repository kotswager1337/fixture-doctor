"""Run the CLI repair workflow using a disposable Godot project."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def step(*args, expected=0):
    command = [sys.executable, "-m", "fixture_doctor.cli", *map(str, args)]
    result = subprocess.run(command, capture_output=True, encoding="utf-8")
    if result.returncode != expected:
        raise RuntimeError(f"{args[0]} returned {result.returncode}: {result.stderr}")
    return result.stdout


def main():
    with tempfile.TemporaryDirectory(prefix="fixture-doctor-agent-") as directory:
        root = Path(directory)
        project = root / "game"
        assets = project / "assets"
        assets.mkdir(parents=True)
        (project / "project.godot").write_text("config_version=5", encoding="utf-8")
        (assets / "Player.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
        scene = project / "main.tscn"
        scene.write_text('[ext_resource type="Texture2D" path="res://assets/Player.svg" id="1"]\n', encoding="utf-8")
        (assets / "Player.svg").rename(assets / "moved.svg")
        (assets / "moved.svg").rename(assets / "player.svg")
        before = json.loads(step("check", project, "--format", "json", expected=1))
        finding, = before["findings"]
        if finding["code"] != "CASE_MISMATCH":
            raise RuntimeError("The rename must cause a case mismatch.")
        plan = root / "plan.json"
        preview = json.loads(step("suggest-fixes", project, "--format", "json", "--save-plan", plan))
        verified = json.loads(step("verify-fix", project, plan, "--source", scene.name))
        step("apply-fix", project, plan, "--source", scene.name, "--apply")
        after = json.loads(step("check", project, "--format", "json"))
        if after["findings"] or not verified["resolved"]:
            raise RuntimeError("The rescan did not resolve the problem.")
        print(json.dumps({"before": before, "preview": preview, "verified": verified, "after": after}, indent=2))


if __name__ == "__main__":
    main()
