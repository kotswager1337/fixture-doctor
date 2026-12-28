"""Review, fix, recheck and export one disposable Godot project."""
import argparse
import json
import shutil
import tempfile
from pathlib import Path

from clone_demo import TEXTURE, git
from pilot_demo import inspect_command, run_export


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True)
    parser.add_argument("--godot", required=True)
    parser.add_argument("--reports", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="fixture-doctor-release-") as directory:
        root = Path(directory)
        project = root / "game"
        shutil.copytree(Path(__file__).with_name("export_demo"), project)
        (project / ".gitignore").write_text(".godot/\n*.import\n", encoding="utf-8")
        (project / "Icon.svg").write_text(TEXTURE, encoding="utf-8")
        stage = project / "main.tscn"
        scene = stage.read_text(encoding="utf-8").replace("load_steps=2", "load_steps=3")
        scene = scene.replace('[node name="Main"', '[ext_resource type="Texture2D" path="res://Icon.svg" id="2_icon"]\n\n[node name="Main"')
        scene += '\n[node name="Icon" type="Sprite2D" parent="."]\ntexture = ExtResource("2_icon")\n'
        stage.write_text(scene, encoding="utf-8")
        (project / "outer.tscn").write_text(
            '[gd_scene load_steps=2 format=3]\n\n'
            '[ext_resource type="PackedScene" path="res://main.tscn" id="1_main"]\n\n'
            '[node name="Outer" instance=ExtResource("1_main")]\n', encoding="utf-8",
        )
        git(project, "init", "-b", "main")
        git(project, "add", ".")
        git(project, "commit", "-m", "Initial game")
        base = git(project, "rev-parse", "HEAD")
        git(project, "mv", "Icon.svg", "renamed.svg")
        git(project, "mv", "renamed.svg", "icon.svg")
        git(project, "commit", "-m", "Rename texture")
        failing = git(project, "rev-parse", "HEAD")

        def command(verb, *tokens, expected=0, artifact=None):
            stdout = inspect_command([args.cli, verb, str(project), *map(str, tokens)], expected)
            if artifact:
                (root / artifact).write_text(stdout, encoding="utf-8")
            return stdout

        command("review-pr", "--base", base, "--head", failing, "--report", root / "review-before.json", expected=1)
        review = json.loads((root / "review-before.json").read_text(encoding="utf-8"))
        impacted = {chain[0]["source"] for item in review["impact"] if item["resource"] == "Icon.svg"
                    for chain in item["scenes"]}
        if impacted != {"main.tscn", "outer.tscn"}:
            raise RuntimeError(f"The PR report did not locate the exact affected scenes: {impacted}")
        plan = root / "repair-plan.json"
        command("suggest-fixes", "--save-plan", plan, "--format", "json", artifact="preview.json")
        command("verify-fix", plan, "--source", "main.tscn", artifact="verified-fix.json")
        command("apply-fix", plan, "--source", "main.tscn", "--apply")
        command("check", "--format", "json", artifact="check-after.json")
        git(project, "commit", "-am", "Fix texture reference")
        repaired = git(project, "rev-parse", "HEAD")
        command("review-pr", "--base", base, "--head", repaired, "--report", root / "review-after.json")
        run_export(args.cli, root, args.godot, project=project)
        args.reports.mkdir(parents=True, exist_ok=False)
        for report in sorted(root.glob("*.json")):
            shutil.copyfile(report, args.reports / report.name)
    print("PR review, approved fix, clean rescan and both Windows export outcomes verified.")


if __name__ == "__main__":
    main()
