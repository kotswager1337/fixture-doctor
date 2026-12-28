"""Validate project-specific requirements expressed in a TOML file."""
import json
import sys
import tomllib
from pathlib import Path

from .graph import resource_name
from .scan import check_reference, declarations


def load(path):
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    if set(data) != {"project"} or not isinstance(data["project"], dict):
        raise ValueError("Expected a [project] policy table.")
    policy = data["project"]
    if not policy or set(policy) - {"require_main_scene", "required_resources", "required_import_sidecars"}:
        raise ValueError("Expected a main scene, resource or import sidecar requirement.")
    require_main = policy.get("require_main_scene", False)
    paths = policy.get("required_resources", [])
    sidecars = policy.get("required_import_sidecars", [])
    if not isinstance(sidecars, list) or not all(isinstance(item, str) and item.endswith(".import") for item in sidecars):
        raise ValueError("required_import_sidecars must contain res:// paths ending in .import.")
    if any(not item.startswith("res://") for item in sidecars):
        raise ValueError("required_import_sidecars must contain res:// paths.")
    if type(require_main) is not bool or not isinstance(paths, list):
        raise ValueError("require_main_scene must be boolean and required_resources must be a list.")
    if any(not isinstance(path, str) or not path.startswith("res://") for path in paths):
        raise ValueError("Each required resource must be a res:// path.")
    return require_main, sorted({resource_name(path) for path in paths}), sorted({resource_name(path) for path in sidecars})


def inspect(root, policy):
    require_main, names, sidecars = policy
    project = root / "project.godot"
    if not project.is_file():
        raise ValueError("Expected a project.godot file.")
    references = [("required_resources", "res://" + name) for name in names]
    references.extend(("required_import_sidecars", "res://" + name) for name in sidecars)
    findings = []
    if require_main:
        candidates = [reference for _, reference, valid, kind, _ in
                      declarations(project.read_text(encoding="utf-8-sig").splitlines(), True)
                      if valid and kind == "project.run/main_scene" and reference.startswith("res://")]
        if len(candidates) != 1:
            findings.append({"rule": "require_main_scene", "code": "MAIN_SCENE_NOT_DECLARED",
                             "reference": None, "detail": "Declare one explicit res:// main scene path."})
        else:
            references.append(("require_main_scene", candidates[0]))
    incomplete = False
    for rule, reference in references:
        def collect(code, hint, severity="problem", found=None):
            nonlocal incomplete
            incomplete |= severity in {"error", "scope"}
            findings.append({"rule": rule, "code": code, "reference": reference, "detail": hint, "found": found})
        check_reference(root, reference, collect)
    code = 2 if incomplete else int(bool(findings))
    return {"schema_version": 1, "findings": findings, "exit_code": code}


def add_command(commands):
    parser = commands.add_parser("check-policy", help="Validate a local project against explicit TOML requirements")
    parser.add_argument("project", type=Path)
    parser.add_argument("--policy", type=Path, required=True)


def run_cli(args):
    try:
        report = inspect(args.project, load(args.policy))
    except (OSError, ValueError) as error:
        print(f"PROJECT_POLICY_ERROR  {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return report["exit_code"]
