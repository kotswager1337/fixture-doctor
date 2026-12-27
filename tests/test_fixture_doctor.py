import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from fixture_doctor import __version__
from fixture_doctor.cli import escape_annotation
from fixture_doctor.scan import scan


def resource(path, attributes=""):
    return f'[ext_resource type="Texture2D" path="{path}" id="1" {attributes}]'


class FixtureDoctorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / "Zażółć demo"
        self.write("project.godot", "config_version=5\n")

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "fixture_doctor.cli", *map(str, args)],
            capture_output=True, encoding="utf-8", check=False, cwd=self.base,
            env={**os.environ, "GITHUB_WORKSPACE": str(self.base)},
        )

    def test_release_65_dependency_edges_identify_source_and_provenance(self):
        self.write("base.tscn", resource("res://missing.svg"))
        declaration = '[ext_resource type="PackedScene" path="res://base.tscn" id="1_base"]'
        self.write("child.tscn", declaration + '\n[node name="Inherited" instance=ExtResource("1_base")]')
        self.write("main.tscn", declaration + '\n[node name="Main" type="Node"]\n'
                   '[node name="Subscene" parent="." instance=ExtResource("1_base")]')
        self.write("loader.gd", 'extends Node\nconst BASE = preload("res://base.tscn")')
        run = self.cli("dependents", self.root, "missing.svg", "--format", "json")
        self.assertEqual(run.returncode, 0, run.stderr)
        chains = json.loads(run.stdout)["chains"]
        first = {chain[0]["source"]: (chain[0]["origin"], chain[0]["line"]) for chain in chains}
        self.assertEqual(first, {
            "base.tscn": ("resource_declaration", 1), "child.tscn": ("scene_inheritance", 1),
            "main.tscn": ("scene_instance", 1), "loader.gd": ("script_literal", 2),
        })

    def test_release_66_inherited_nodes_report_explicit_property_overrides(self):
        self.write("base.tscn", resource("res://missing.svg") + '\n[node name="Base" type="Node"]\n'
                   '[node name="Icon" type="Sprite2D" parent="."]\ntexture = ExtResource("1")\n')
        self.write("child.tscn", '[ext_resource type="PackedScene" path="res://base.tscn" id="1_base"]\n'
                   + resource("res://override.svg") + '\n[node name="Child" instance=ExtResource("1_base")]\n'
                   '[node name="Icon" parent="." index="0"]\ntexture = ExtResource("1")\n')
        overridden = self.cli("dependents", self.root, "override.svg", "--format", "json")
        self.assertEqual(overridden.returncode, 0, overridden.stderr)
        chain, = json.loads(overridden.stdout)["chains"]
        self.assertEqual(chain[0]["properties"], [{"node": "Icon", "property": "texture",
                                                    "line": 5, "context": "override"}])
        inherited = self.cli("dependents", self.root, "missing.svg", "--format", "json")
        self.assertEqual(inherited.returncode, 0, inherited.stderr)
        chain = next(chain for chain in json.loads(inherited.stdout)["chains"] if chain[0]["source"] == "child.tscn")
        self.assertEqual([edge["target"] for edge in chain], ["base.tscn", "missing.svg"])
        self.assertEqual(chain[1]["properties"][0]["context"], "assigned")

    def test_release_67_animation_library_keeps_missing_animation_and_scene_chain(self):
        self.write("library.tres", '[ext_resource type="Animation" path="res://walk.tres" id="1_walk"]\n')
        self.write("animated.tscn", '[ext_resource type="AnimationLibrary" path="res://library.tres" id="1_lib"]\n')
        result = self.cli("check", self.root, "--format", "json")
        self.assertEqual(result.returncode, 1, result.stderr)
        finding, = json.loads(result.stdout)["findings"]
        self.assertEqual((finding["code"], finding["source"], finding["line"]),
                         ("MISSING_RESOURCE", "library.tres", 1))
        graph = self.cli("dependents", self.root, "walk.tres", "--format", "json")
        self.assertEqual(graph.returncode, 0, graph.stderr)
        chain = next(chain for chain in json.loads(graph.stdout)["chains"] if len(chain) == 2)
        self.assertEqual([edge["origin"] for edge in chain], ["animation_library", "animation_resource"])

    def test_release_68_detects_stale_import_sidecar_with_existing_asset(self):
        self.write("assets/icon.svg", "<svg/>")
        sidecar = self.write("assets/icon.svg.import", '[remap]\nimporter="texture"\n'
                             '[deps]\nsource_file="res://assets/icon.svg"\n'
                             'dest_files=["res://.godot/imported/icon.ctex"]\n')
        valid = self.cli("inspect-imports", self.root)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertEqual(json.loads(valid.stdout)["checked_sidecars"], 1)
        sidecar.write_text('[deps]\nsource_file="res://assets/gone.svg"\n', encoding="utf-8")
        stale = self.cli("inspect-imports", self.root)
        self.assertEqual(stale.returncode, 1, stale.stderr)
        self.assertEqual([item["code"] for item in json.loads(stale.stdout)["findings"]],
                         ["IMPORT_SOURCE_MISMATCH", "IMPORT_SOURCE_MISSING"])

    def test_release_69_names_the_affected_locale_in_a_missing_remap(self):
        self.write("project.godot", 'config_version=5\n[internationalization]\nlocale/translation_remaps={\n'
                   '"res://voice.ogg": PackedStringArray("res://voice-en.ogg:en", "res://voice-pl.ogg:pl_PL")\n}\n')
        self.write("voice-en.ogg", b"sample")
        output = self.cli("check", self.root, "--format", "json")
        self.assertEqual(output.returncode, 1, output.stderr)
        finding, = json.loads(output.stdout)["findings"]
        self.assertEqual((finding["code"], finding["line"], finding["reference"], finding["reference_type"]),
                         ("MISSING_RESOURCE", 4, "res://voice-pl.ogg", "localization.remap.pl_PL"))

    def test_release_70_validates_project_policy_requirements_and_invalid_toml(self):
        path = self.write("policy.toml", '[project]\nrequire_main_scene = true\n'
                          'required_resources = ["res://needed.svg"]\n')
        check = self.cli("check-policy", self.root, "--policy", path)
        self.assertEqual(check.returncode, 1, check.stderr)
        self.assertEqual([item["code"] for item in json.loads(check.stdout)["findings"]],
                         ["MAIN_SCENE_NOT_DECLARED", "MISSING_RESOURCE"])
        self.write("project.godot", 'config_version=5\n[application]\nrun/main_scene="res://main.tscn"\n')
        self.write("main.tscn", '[gd_scene format=3]\n')
        self.write("needed.svg", "<svg/>")
        self.assertEqual(self.cli("check-policy", self.root, "--policy", path).returncode, 0)
        self.write("policy.toml", '[project]\nrequired_resources = ["res://../outside"]\n')
        invalid = self.cli("check-policy", self.root, "--policy", path)
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("PROJECT_POLICY_ERROR", invalid.stderr)

    def test_release_72_pack_contract_rejects_missing_member_and_wrong_platform_format(self):
        contract = self.write("release.toml", '[platform.windows]\nformat="zip"\n'
                              'required=["game.exe","runtime.json"]\nmax_uncompressed_bytes=4\n')
        archive = self.root / "game.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("game.exe", "game")
        check = self.cli("check-pack", archive, "--contract", contract, "--platform", "windows")
        self.assertEqual(check.returncode, 1, check.stderr)
        self.assertEqual(json.loads(check.stdout)["missing"], ["runtime.json"])
        wrong = self.cli("check-pack", archive.with_suffix(".pck"), "--contract", contract, "--platform", "windows")
        self.assertEqual(wrong.returncode, 1, wrong.stderr)
        self.assertEqual(json.loads(wrong.stdout)["violations"], ["wrong_format"])

    def test_release_73_compares_ready_archives_with_before_after_fingerprints(self):
        first, second = self.root / "first.zip", self.root / "second.zip"
        for path, members in ((first, {"same": "v1", "removed": "x"}), (second, {"same": "v2", "added": "y"})):
            with zipfile.ZipFile(path, "w") as bundle:
                for name, value in members.items():
                    bundle.writestr(name, value)
        result = self.cli("compare-packs", first, second, "--details")
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = json.loads(result.stdout)["entries"]
        self.assertEqual([entry["path"] for entry in entries], ["added", "removed", "same"])
        self.assertIsNone(entries[0]["before"])
        self.assertIsNone(entries[1]["after"])
        self.assertNotEqual(entries[2]["before"]["sha256"], entries[2]["after"]["sha256"])
        self.assertEqual(entries[2]["after"]["size"], 2)

    def test_release_74_desktop_steps_report_progress_and_require_order(self):
        script = self.write("probe.py", 'print("LEVEL_READY")\nprint("START")\n')
        args = ("test-desktop", sys.executable, "--trusted", "--step", "start=START", "--step", "level=LEVEL_READY")
        failed = self.cli(*args, f"--argument={script}")
        self.assertEqual(failed.returncode, 1, failed.stderr)
        self.assertEqual(json.loads(failed.stdout)["reason"], "exited_before_ready")
        self.assertEqual(json.loads(failed.stdout)["completed_steps"], ["start"])
        script.write_text('print("START")\nprint("LEVEL_READY")\n', encoding="utf-8")
        passed = self.cli(*args, f"--argument={script}")
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertEqual(json.loads(passed.stdout)["completed_steps"], ["start", "level"])

    def test_release_76_reports_verified_artifact_bytes_and_unverified_commit_claim(self):
        artifact = self.root / "game.zip"
        with zipfile.ZipFile(artifact, "w") as archive:
            archive.writestr("fixture-release.json", '{"version":"1.0.0"}')
        commit = "a" * 40
        path = self.write("artifact.json", json.dumps({
            "version": "1.0.0", "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(), "commit": commit,
        }))
        result = self.cli("verify-artifact", artifact, path, "--version", "1.0.0", "--commit", commit)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["checks"], {"bytes": "match", "embedded_version": "match", "commit": "claim_compared"})
        self.assertEqual(report["provenance"], "metadata_claim_only")

    def test_release_77_installed_schema_validates_check_report(self):
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            self.skipTest("Install jsonschema to validate the packaged schema.")
        schema = self.cli("report-schema", "check")
        self.assertEqual(schema.returncode, 0, schema.stderr)
        validator = Draft202012Validator(json.loads(schema.stdout))
        self.write("scene.tscn", resource("res://missing.svg"))
        result = self.cli("check", self.root, "--format", "json")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        validator.validate(report)
        del report["findings"][0]["code"]
        self.assertFalse(validator.is_valid(report))

    def test_release_78_explains_a_saved_finding_and_effective_policy(self):
        self.write("scene.tscn", resource("res://missing.svg"))
        rules = self.write("rules.toml", '[rules]\nMISSING_RESOURCE = "warning"')
        check = self.cli("check", self.root, "--rules", rules, "--format", "json")
        self.assertEqual(check.returncode, 0, check.stderr)
        finding, = json.loads(check.stdout)["findings"]
        report = self.write("report.json", check.stdout)
        explain = self.cli("explain", "--report", report, "--finding-id", finding["finding_id"])
        self.assertEqual(explain.returncode, 0, explain.stderr)
        match, = json.loads(explain.stdout)["matches"]
        self.assertEqual(match["finding"]["source"], "scene.tscn")
        self.assertEqual(match["rule_decision"]["effective_level"], "warning")

    def test_release_79_fix_preview_shows_dependent_scenes_and_diff(self):
        self.write("assets/player.svg", "<svg/>")
        original = self.write("nested.tscn", resource("res://assets/Player.svg"))
        self.write("main.tscn", '[ext_resource type="PackedScene" path="res://nested.tscn" id="1"]')
        result = self.cli("suggest-fixes", self.root, "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        draft, = json.loads(result.stdout)["proposals"]
        self.assertEqual(draft["source"], "nested.tscn")
        self.assertEqual(draft["dependent_scenes"], ["main.tscn"])
        self.assertIn("res://assets/player.svg", draft["diff"])
        self.assertIn("res://assets/Player.svg", original.read_text(encoding="utf-8"))

    def test_release_80_approved_fix_is_rescanned_only_in_a_copy(self):
        self.write("assets/player.svg", "<svg/>")
        source = self.write("main.tscn", resource("res://assets/Player.svg"))
        original = source.read_bytes()
        plan = self.root.parent / "plan.json"
        preview = self.cli("suggest-fixes", self.root, "--save-plan", plan)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        done = self.cli("verify-fix", self.root, plan, "--source", "main.tscn")
        self.assertEqual(done.returncode, 0, done.stderr)
        details = json.loads(done.stdout)
        self.assertEqual((details["before_exit_code"], details["after_exit_code"]), (1, 0))
        self.assertEqual(len(details["resolved"]), 1)
        self.assertEqual(details["new"], [])
        self.assertEqual(source.read_bytes(), original)

    def test_release_84_cached_graph_matches_full_scan_after_add_rename_delete(self):
        cache = self.root.parent / "graph-cache.json"
        current = self.write("a.tscn", resource("res://missing.svg"))
        for expected, change in (
                ({"a.tscn"}, lambda: None),
                ({"a.tscn", "b.tscn"}, lambda: self.write("b.tscn", resource("res://missing.svg"))),
                ({"a.tscn", "c.tscn"}, lambda: (self.root / "b.tscn").rename(self.root / "c.tscn")),
                ({"c.tscn"}, current.unlink)):
            change()
            args = ("dependents", self.root, "missing.svg", "--format", "json")
            cached = self.cli(*args, "--cache", cache)
            full = self.cli(*args)
            self.assertEqual((cached.returncode, full.returncode), (0, 0), cached.stderr)
            self.assertEqual(cached.stdout, full.stdout)
            self.assertEqual({chain[0]["source"] for chain in json.loads(full.stdout)["chains"]}, expected)

    def test_release_85_parallel_project_result_matches_serial_result(self):
        for name in ("b", "a", "c"):
            self.write(f"{name}/project.godot", "config_version=5")
            self.write(f"{name}/main.tscn", resource("res://missing.svg"))
        args = ("check-all", self.root, "--format", "json")
        serial = self.cli(*args)
        parallel = self.cli(*args, "--jobs", "3")
        self.assertEqual((serial.returncode, parallel.returncode), (1, 1), parallel.stderr)
        self.assertEqual(serial.stdout, parallel.stdout)
        self.assertEqual([row["project"] for row in json.loads(parallel.stdout)["projects"]], [".", "a", "b", "c"])

    def test_release_86_multi_project_page_has_escaped_project_and_filter_data(self):
        path = self.write("projects.json", json.dumps({"projects": [
            {"project": "team/<demo>", "findings": [{"code": "MISSING_RESOURCE", "source": "main.tscn",
              "line": 8, "reference": "res://asset.svg"}]},
        ]}))
        output = self.root / "report.html"
        result = self.cli("html-report", path, "--output", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        html = output.read_text(encoding="utf-8")
        self.assertIn("team/&lt;demo&gt;", html)
        self.assertIn('data-code="MISSING_RESOURCE" data-stage="Static check"', html)
        self.assertIn('id="code"', html)
        self.assertIn('id="stage"', html)
        self.assertIn("main.tscn:8", html)

    def test_release_87_incomplete_history_does_not_infer_resolution(self):
        item = {"finding_id": "issue", "severity": "problem"}
        first = self.write("first.json", json.dumps({"schema_version": 4, "exit_code": 1, "findings": [item]}))
        partial = self.write("partial.json", json.dumps({"schema_version": 4, "exit_code": 2, "findings": []}))
        final = self.write("final.json", json.dumps({"schema_version": 4, "exit_code": 0, "findings": []}))
        result = self.cli("report-history", f"v1={first}", f"v2={partial}", f"v3={final}")
        self.assertEqual(result.returncode, 2, result.stderr)
        rows = json.loads(result.stdout)["releases"]
        self.assertEqual(rows[1]["resolved"], [])
        self.assertEqual(rows[2]["compared_to"], "v1")
        self.assertEqual(rows[2]["resolved"], ["issue"])

    def test_release_88_filtered_fix_preserves_other_local_edits_and_rejects_stale_source(self):
        self.write("assets/player.svg", "<svg/>")
        selected = self.write("selected.tscn", resource("res://assets/Player.svg"))
        other = self.write("other.tscn", resource("res://assets/Player.svg"))
        plan = self.root.parent / "approved.json"
        preview = self.cli("suggest-fixes", self.root, "--code", "CASE_MISMATCH", "--source", "selected.tscn", "--save-plan", plan)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual([row["source"] for row in json.loads(plan.read_text())["files"]], ["selected.tscn"])
        other.write_text("; my local edit\n", encoding="utf-8")
        selected.write_text("; changed\n" + selected.read_text(encoding="utf-8"), encoding="utf-8")
        stale = self.cli("apply-fix", self.root, plan, "--source", "selected.tscn", "--apply")
        self.assertEqual(stale.returncode, 2)
        self.assertTrue(selected.read_text().startswith("; changed"))
        self.assertEqual(other.read_text(), "; my local edit\n")

    def test_release_89_reports_oversized_and_invalid_sources_without_losing_other_findings(self):
        oversized = self.write("Zażółć large.tscn", b"")
        with oversized.open("r+b") as stream:
            stream.truncate(16 * 1024 * 1024 + 1)
        self.write("bad.tscn", b"\xff")
        self.write("normal.tscn", resource("res://missing.svg"))
        result = self.cli("check", self.root, "--format", "json")
        self.assertEqual(result.returncode, 2, result.stderr)
        codes = {item["source"]: item["code"] for item in json.loads(result.stdout)["findings"]}
        self.assertEqual(codes, {"Zażółć large.tscn": "SOURCE_TOO_LARGE", "bad.tscn": "READ_ERROR",
                                 "normal.tscn": "MISSING_RESOURCE"})

    def test_multiple_resources_uid_and_path_and_project_settings(self):
        self.write("assets/player.png", b"\x00\xff")
        self.write("data.tres", resource("res://assets/player.png"))
        self.write("scene.tscn", "\n".join([
            resource("res://assets/player.png", 'uid="uid://fake"'),
            resource("res://data.tres"),
            '[ext_resource type="PackedScene" uid="uid://only" id="3"]',
        ]))
        self.write("project.godot", '[application]\nrun/main_scene="res://scene.tscn"\n'
                  'config/icon="res://assets/player.png"\n')
        result = scan(self.root)
        self.assertEqual((result.exit_code, result.files_scanned, result.references_checked), (0, 3, 5))
        self.assertEqual([item.code for item in result.findings], ["UID_ONLY"])

    def test_autoload_checks_scripts_and_scenes_with_or_without_singleton_marker(self):
        self.write("scripts/state.gd", "extends Node\n")
        self.write("scene.tscn", "[gd_scene format=3]\n")
        self.write("project.godot", '\n'.join([
            "[autoload] ; registered startup resources",
            'State="*res://scripts/state.gd"',
            'Scene="res://scene.tscn"',
            '; Ignored="*res://missing.gd"',
            'Other="*res://scripts/State.gd"',
            'Broken=res://missing.gd',
            'Missing="res://missing.tscn"',
            "[unrelated]",
            'Decoy="*res://missing.gd"',
        ]))
        result = scan(self.root)
        self.assertEqual((result.exit_code, result.references_checked), (2, 4))
        self.assertEqual([(item.code, item.line) for item in result.findings],
                         [("CASE_MISMATCH", 5), ("PARSE_ERROR", 6), ("MISSING_RESOURCE", 7)])
        self.assertEqual(result.findings[0].reference, "*res://scripts/State.gd")
        self.assertEqual(result.findings[0].found, "res://scripts/state.gd")

    def test_reference_type_with_unicode_and_unchecked_declarations(self):
        self.write("project.godot", '[application] # comment\nconfig/icon="res://brak ą.svg"\n')
        self.write("resource.tres", resource("res://nie ma; # ż.png") + " ; trailing comment")
        self.write("scene.tscn", '; decoy\n[ext_resource path="res://unterminated]\n')
        result = scan(self.root)
        self.assertEqual(result.exit_code, 2)
        self.assertEqual([(item.source, item.line, item.code, item.reference_type)
                          for item in result.findings], [
            ("project.godot", 2, "MISSING_RESOURCE", "project.config/icon"),
            ("resource.tres", 1, "MISSING_RESOURCE", "ext_resource"),
            ("scene.tscn", 2, "PARSE_ERROR", "ext_resource"),
        ])
        self.assertEqual(result.findings[1].reference, "res://nie ma; # ż.png")
        self.assertIn("Unchecked declaration", result.findings[2].hint)

    def test_gdscript_literal_calls_ignore_comments_strings_and_methods(self):
        self.write("helper.gd", "\n".join([
            'extends Node',
            '# preload("res://comment.svg")',
            "var note = 'load(\"res://decoy.svg\")'",
            'var doc = """example',
            'load("res://multiline_decoy.svg")"""',
            'var external = custom.load("res://method.svg")',
            'const THEME = preload(',
            '    "res://missing theme.tres")',
            "var texture = load('res://present.svg')",
            'var dynamic = load("res://" + name)',
        ]))
        self.write("present.svg", b"")
        result = scan(self.root)
        self.assertEqual((result.exit_code, result.references_checked), (1, 2))
        self.assertEqual([(item.code, item.line, item.reference_type) for item in result.findings], [
            ("MISSING_RESOURCE", 7, "gdscript.preload"),
            ("DYNAMIC_REFERENCE", 10, "gdscript.load"),
        ])
        self.assertEqual([item.certainty for item in result.findings], ["confirmed", "unverified"])

    def test_dependents_command_transitive_chain_and_cycle(self):
        self.write("main.tscn", resource("res://level.tscn"))
        self.write("level.tscn", resource("res://main.tscn") + "\n" + resource("res://player.png"))
        command = self.cli("dependents", self.root, "res://player.png", "--format", "json")
        self.assertEqual(command.returncode, 0, command.stderr)
        chains = json.loads(command.stdout)["chains"]
        self.assertEqual([[(edge["source"], edge["line"], edge["target"]) for edge in chain]
                          for chain in chains], [
            [("level.tscn", 2, "player.png")],
            [("main.tscn", 1, "level.tscn"), ("level.tscn", 2, "player.png")],
        ])

    def test_baseline_keeps_existing_visible_and_blocks_new_duplicates(self):
        missing = resource("res://missing.svg")
        self.write("scene.tscn", missing)
        baseline = self.base / "known.json"
        saved = self.cli("baseline", self.root, baseline)
        self.assertEqual(saved.returncode, 0, saved.stderr)
        previous = baseline.read_bytes()
        self.write("scene.tscn", "; shifted\n" + missing)
        command = ("check", self.root, "--baseline", baseline, "--format", "json")
        checked = self.cli(*command)
        self.assertEqual(checked.returncode, 0, checked.stdout)
        self.assertEqual(json.loads(checked.stdout)["baseline"]["entries"][0]["status"], "existing")
        self.write("scene.tscn", missing + "\n" + missing)
        checked = self.cli(*command)
        self.assertEqual(checked.returncode, 1, checked.stdout)
        self.assertEqual(json.loads(checked.stdout)["baseline"]["new"], 1)
        self.assertEqual(self.cli("baseline", self.root, baseline).returncode, 2)
        self.assertEqual(baseline.read_bytes(), previous)

    def test_check_all_discovers_and_isolates_nested_projects(self):
        for project in ("examples/demo", "addons/sample"):
            self.write(f"{project}/project.godot", "config_version=5")
            self.write(f"{project}/main.tscn", resource("res://player.png"))
        self.write("examples/demo/player.png", b"")
        self.write("main.tscn", resource("res://examples/demo/player.png"))
        command = ("check-all", self.root, "--format", "json")
        checked = self.cli(*command)
        self.assertEqual(checked.returncode, 1, checked.stdout)
        projects = {item["project"]: item for item in json.loads(checked.stdout)["projects"]}
        self.assertEqual(set(projects), {".", "addons/sample", "examples/demo"})
        self.assertEqual(projects["."]["files_scanned"], 2)
        self.assertIn("OTHER_PROJECT_RESOURCE", [item["code"] for item in projects["."]["findings"]])
        self.assertEqual(projects["addons/sample"]["exit_code"], 1)
        self.assertEqual(projects["examples/demo"]["exit_code"], 0)
        config = self.write("fixture-doctor.toml", 'projects = ["examples/demo"]')
        checked = self.cli(*command, "--config", config)
        self.assertEqual(checked.returncode, 0, checked.stdout)
        self.assertEqual(len(json.loads(checked.stdout)["projects"]), 1)

    def test_export_detects_static_conflict_and_unsupported_preset(self):
        self.write("main.tscn", resource("res://level.tscn"))
        self.write("level.tscn", resource("res://assets/player.png"))
        self.write("assets/player.png", b"")
        self.write("export_presets.cfg", "\n".join([
            "[preset.0]",
            'name="Linux"',
            'export_filter="all_resources"',
            'exclude_filter="debug/*, assets/*.png" ; ignored text',
            "[preset.0.options]",
            'application/name="Not a preset"',
            "[preset.1]",
            'name="Selected"',
            'export_filter="scenes"',
        ]))
        checked = self.cli("check-export", self.root, "--format", "json")
        self.assertEqual(checked.returncode, 1, checked.stdout)
        result = json.loads(checked.stdout)
        conflict, = result["potential_conflicts"]
        self.assertEqual((conflict["preset"], conflict["line"], conflict["target"]),
                         ("Linux", 4, "assets/player.png"))
        self.assertFalse(result["export_executed"])
        self.assertEqual(result["untested"][0]["preset"], "Selected")
        unchecked = self.cli("check-export", self.root, "--preset", "Selected")
        self.assertEqual(unchecked.returncode, 2, unchecked.stdout)

    def test_suggest_fixes_previews_only_verified_spelling_and_uid_target(self):
        self.write("assets/player.svg", b"")
        self.write("assets/helper.gd", "extends Node\n")
        self.write("assets/helper.gd.uid", "uid://helper\n")
        scene = self.write("scene.tscn", "\r\n".join([
            resource("res://assets/Player.svg"),
            resource("res://assets/old.gd", 'uid="uid://helper"'),
            resource("res://unknown.svg"),
            '',
        ]))
        original = scene.read_bytes()
        fixed = self.cli("suggest-fixes", self.root)
        self.assertEqual(fixed.returncode, 0, fixed.stderr)
        self.assertIn("+++ b/scene.tscn", fixed.stdout)
        self.assertIn('path="res://assets/player.svg"', fixed.stdout)
        self.assertIn('path="res://assets/helper.gd"', fixed.stdout)
        self.assertIn("Exact spelling verified", fixed.stderr)
        self.assertIn("declared UID", fixed.stderr)
        self.assertEqual(scene.read_bytes(), original)
        self.write("assets/another.gd", "extends Node\n")
        self.write("assets/another.gd.uid", "uid://helper\n")
        ambiguous = self.cli("suggest-fixes", self.root)
        self.assertNotIn('path="res://assets/helper.gd"', ambiguous.stdout)
        self.assertEqual(scene.read_bytes(), original)

    def test_finding_identity_survives_line_shifts_and_retains_duplicates(self):
        declaration = resource("res://missing.svg")
        self.write("scene.tscn", declaration)
        original, = scan(self.root).findings
        self.write("scene.tscn", "; shifted\n" + declaration + "\n" + declaration)
        findings = scan(self.root).findings
        self.assertEqual([item.line for item in findings], [2, 3])
        self.assertEqual([item.finding_id for item in findings], [original.finding_id] * 2)

    def test_rule_exception_explains_scope_and_invalid_level(self):
        self.write("scene.tscn", resource("res://missing.svg"))
        path = self.write("rules.toml", '\n'.join([
            "[rules]", 'MISSING_RESOURCE = "error"', "[[exceptions]]",
            'rule = "MISSING_RESOURCE"', 'path = "scene.tscn"', 'reason = "Optional demo asset"',
        ]))
        checked = self.cli("check", self.root, "--rules", path, "--format", "json")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        decision, = json.loads(checked.stdout)["rule_decisions"]
        self.assertEqual(decision["effective_level"], "off")
        explanation = self.cli("explain", "MISSING_RESOURCE", "scene.tscn", "--rules", path)
        self.assertEqual(json.loads(explanation.stdout)["exceptions"][0]["reason"], "Optional demo asset")
        self.write("rules.toml", '[rules]\nMISSING_RESOURCE = "invalid"')
        self.assertEqual(self.cli("check", self.root, "--rules", path).returncode, 2)

    def test_scene_inheritance_and_instance_edges(self):
        self.write("base.tscn", resource("res://missing.svg"))
        declaration = '[ext_resource type="PackedScene" path="res://base.tscn" id="1_base"]'
        self.write("child.tscn", declaration + '\n[node name="Inherited" instance=ExtResource("1_base")]')
        self.write("main.tscn", declaration + '\n[node name="Main" type="Node"]\n'
                   '[node name="Subscene" parent="." instance=ExtResource("1_base")]')
        result = self.cli("dependents", self.root, "res://missing.svg", "--format", "json")
        self.assertEqual(result.returncode, 0, result.stderr)
        chains = json.loads(result.stdout)["chains"]
        kinds = {chain[0]["source"]: chain[0]["reference_type"] for chain in chains}
        self.assertEqual(kinds["child.tscn"], "scene.inherited")
        self.assertEqual(kinds["main.tscn"], "scene.instance")

    def test_shader_includes_chain_cycle_and_comment(self):
        self.write("material.tres", resource("res://fx/first.gdshader"))
        self.write("fx/first.gdshader", '/* #include "ignored.gdshaderinc" */\n#include "second.gdshaderinc"')
        self.write("fx/second.gdshaderinc", '#include "loop.gdshaderinc"\n#include "missing.gdshaderinc"')
        self.write("fx/loop.gdshaderinc", '#include "second.gdshaderinc"')
        result = scan(self.root)
        finding, = result.findings
        self.assertEqual((finding.reference, finding.reference_type, finding.line),
                         ("res://fx/missing.gdshaderinc", "shader.include", 2))
        command = self.cli("dependents", self.root, "fx/missing.gdshaderinc", "--format", "json")
        chains = json.loads(command.stdout)["chains"]
        material = next(chain for chain in chains if chain[0]["source"] == "material.tres")
        self.assertEqual(len(material), 3)

    def test_gltf_external_buffer_and_embedded_images(self):
        self.write("models/model.gltf", json.dumps({
            "buffers": [{"uri": "mesh%20data.bin"}],
            "images": [{"uri": "data:image/png;base64,eA=="}, {"bufferView": 0}],
        }))
        result = scan(self.root)
        finding, = result.findings
        self.assertEqual((finding.code, finding.reference_type, finding.reference),
                         ("MISSING_RESOURCE", "gltf.buffers", "res://models/mesh data.bin"))
        self.assertEqual(result.references_checked, 1)

    def test_active_and_inactive_addon_scripts_and_autoload(self):
        self.write("project.godot", '[editor_plugins]\nenabled=PackedStringArray("res://addons/active/plugin.cfg")'
                   '\n[autoload]\nRuntime="*res://missing_runtime.gd"')
        for path in ("active", "inactive"):
            self.write(f"addons/{path}/plugin.cfg", '[plugin]\nscript="missing.gd"')
        findings = scan(self.root).findings
        self.assertEqual([(item.reference_type, item.severity) for item in findings], [
            ("plugin.active", "problem"), ("plugin.inactive", "scope"), ("project.autoload", "problem"),
        ])

    def test_fileaccess_literal_json_inputs_and_export_chain(self):
        self.write("scene.tscn", resource("res://reader.gd"))
        self.write("data.json", "{}")
        self.write("reader.gd", '\n'.join([
            'var data = FileAccess.get_file_as_string("res://data.json")',
            '# FileAccess.open("res://ignored.json", FileAccess.READ)',
            "var text = 'FileAccess.get_file_as_bytes(\"res://decoy.json\")'",
            'var lookup = FileAccess.get_file_as_bytes(name)',
        ]))
        self.write("export_presets.cfg", '[preset.0]\nname="Test"\nexclude_filter="*.json"')
        result = scan(self.root)
        finding, = result.findings
        self.assertEqual(finding.code, "DYNAMIC_REFERENCE")
        command = self.cli("check-export", self.root, "--format", "json")
        self.assertEqual(command.returncode, 1, command.stderr)
        conflict, = json.loads(command.stdout)["potential_conflicts"]
        self.assertEqual(conflict["target"], "data.json")

    def test_export_requires_a_new_destination_and_explicit_trust(self):
        target = self.write("old.zip", "preserve bytes")
        command = ("build-export", self.root, "--preset", "Desktop", "--godot", "never-run",
                   "--output", target)
        self.assertEqual(self.cli(*command).returncode, 2)
        checked = self.cli(*command, "--trusted")
        self.assertEqual(checked.returncode, 2, checked.stderr)
        self.assertEqual(json.loads(checked.stdout)["reason"], "choose_new_destination")
        self.assertEqual(target.read_bytes(), b"preserve bytes")

    def test_zip_inventory_confirms_remap_and_preserves_unknowns(self):
        pack = self.root / "sample.zip"
        with zipfile.ZipFile(pack, "w") as archive:
            archive.writestr("asset.svg.import", '[remap]\npath="res://.godot/item.ctex"')
            archive.writestr(".godot/item.ctex", b"asset")
            archive.writestr(".godot/unknown.bin", b"unknown")
        command = self.cli("inspect-pack", pack)
        self.assertEqual(command.returncode, 0, command.stderr)
        report = json.loads(command.stdout)
        self.assertEqual(report["mappings"][0]["status"], "confirmed")
        self.assertEqual(report["unknown_mappings"], [".godot/unknown.bin"])

    def test_desktop_probe_distinguishes_ready_exit_crash_and_timeout(self):
        command = ("test-desktop", sys.executable, "--trusted", "--ready", "READY", "--argument=-c")
        for code, reason in [
            ("print('READY', flush=True)", "ready"),
            ("pass", "exited_before_ready"),
            ("raise SystemExit(4)", "crash"),
            ("import time; time.sleep(20)", "timeout"),
        ]:
            with self.subTest(reason=reason):
                timeout = "1" if reason == "timeout" else "10"
                result = self.cli(*command, "--timeout", timeout, "--argument=" + code)
                self.assertEqual(json.loads(result.stdout)["reason"], reason)

    def test_compare_packs_records_changed_files_and_growth(self):
        old = self.root / "old.zip"
        new = self.root / "new.zip"
        for path, files in ((old, {"gone": "x", "changed": "a"}),
                            (new, {"changed": "bigger", "added": "xyz"})):
            with zipfile.ZipFile(path, "w") as archive:
                for name, value in files.items():
                    archive.writestr(name, value)
        result = self.cli("compare-packs", old, new, "--max-growth-bytes", "1")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual((report["added"], report["removed"], report["changed"]), (["added"], ["gone"], ["changed"]))
        self.assertTrue(report["limit_exceeded"])

    def test_sarif_includes_relative_encoded_paths_and_fingerprints(self):
        self.write("with space.tscn", resource("res://missing.svg"))
        result = self.cli("check", self.root, "--format", "json")
        report = self.write("input.json", result.stdout)
        converted = self.cli("sarif", report)
        self.assertEqual(converted.returncode, 0, converted.stderr)
        sarif = json.loads(converted.stdout)
        finding, = sarif["runs"][0]["results"]
        self.assertEqual(finding["locations"][0]["physicalLocation"]["artifactLocation"]["uri"], "with%20space.tscn")
        self.assertEqual(len(finding["partialFingerprints"]["fixtureDoctorFinding/v1"]), 64)

    def test_matrix_report_marks_missing_job_incomplete(self):
        job = {"id": "win", "platform": "Windows", "godot": "4.5.1", "report": "ok.json"}
        expected = [job, {**job, "id": "linux", "platform": "Linux", "report": "missing.json"}]
        path = self.write("expected.json", json.dumps(expected))
        self.write("ok.json", '{"exit_code": 0}')
        checked = self.cli("matrix-report", path)
        self.assertEqual(checked.returncode, 2, checked.stderr)
        data = json.loads(checked.stdout)
        self.assertFalse(data["complete"])
        self.assertEqual([item["status"] for item in data["jobs"]], ["PASS", "MISSING"])

    def test_verify_artifact_checks_hash_version_and_metadata_only_commit(self):
        pack = self.root / "game.zip"
        with zipfile.ZipFile(pack, "w") as archive:
            archive.writestr("fixture-release.json", '{"version": "1.0.0"}')
        metadata = self.write("artifact.json", json.dumps({
            "sha256": hashlib.sha256(pack.read_bytes()).hexdigest(),
            "version": "1.0.0", "commit": "a" * 40,
        }))
        query = ("verify-artifact", pack, metadata, "--version", "1.0.0", "--commit", "a" * 40)
        checked = self.cli(*query)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(json.loads(checked.stdout)["provenance"], "metadata_claim_only")
        pack.write_bytes(pack.read_bytes() + b"changed")
        checked = self.cli(*query)
        self.assertEqual(checked.returncode, 1, checked.stderr)
        self.assertIn("digest_mismatch", json.loads(checked.stdout)["failures"])

    def test_init_ci_previews_workflow_preserves_existing_files(self):
        workflow = self.write(".github/workflows/review-pr.yml", "name: Existing workflow\n")
        config = self.write("fixture-doctor.toml", 'projects = ["."]\n')
        query = ("init-ci", self.root, "--project", ".", "--tool-commit", "a" * 40)
        checked = self.cli(*query)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertIn("-name: Existing workflow", checked.stdout)
        self.assertIn("a" * 40, checked.stdout)
        self.assertEqual(workflow.read_text(), "name: Existing workflow\n")
        self.assertEqual(self.cli(*query, "--write-config").returncode, 2)
        self.assertEqual(config.read_text(), 'projects = ["."]\n')

    def test_release_54_pr_html_explains_incomplete_analysis(self):
        path = self.write("review.json", json.dumps({
            "new": [], "existing": [], "resolved": [],
            "out_of_scope": {"head": [{"code": "DYNAMIC_REFERENCE", "source": "game.gd", "line": 4}]},
            "errors": ["head: <unavailable>"],
        }))
        output = self.root / "report.html"
        result = self.cli("html-report", path, "--output", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        html = output.read_text(encoding="utf-8")
        self.assertIn("Outside scope (head)", html)
        self.assertIn("DYNAMIC_REFERENCE", html)
        self.assertIn("head: &lt;unavailable&gt;", html)

    def test_release_55_html_sections_have_matching_filter_options(self):
        path = self.write("review.json", json.dumps({
            "new": [{"code": "A", "line": 1}], "existing": [{"code": "B", "line": 2}], "resolved": [],
        }))
        output = self.root / "report.html"
        result = self.cli("html-report", path, "--output", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        html = output.read_text(encoding="utf-8")
        self.assertIn('<option value="1">New</option>', html)
        self.assertIn('<option value="2">Existing</option>', html)
        self.assertIn('<section data-group="2"><h2>Existing</h2>', html)
        self.assertIn("groupFilter.addEventListener('change', filterReports)", html)

    def test_release_56_sarif_preserves_effective_rule_levels(self):
        findings = [{"code": "CASE_MISMATCH", "source": "a.tscn", "line": line, "severity": "problem"}
                    for line in (1, 2, 3)]
        path = self.write("check.json", json.dumps({"findings": findings, "rule_decisions": [
            {"finding_index": 0, "effective_level": "warning"},
            {"finding_index": 1, "effective_level": "off"},
        ]}))
        result = self.cli("sarif", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = json.loads(result.stdout)["runs"][0]["results"]
        self.assertEqual([row["level"] for row in rows], ["warning", "none", "error"])

    def test_release_57_matrix_text_shows_result_counts(self):
        self.write("ok.json", '{"exit_code": 0}')
        path = self.write("matrix.json", json.dumps([
            {"id": "ok", "platform": "Windows", "godot": "4.5", "report": "ok.json"},
            {"id": "missing", "platform": "Linux", "godot": "4.5", "report": "missing.json"},
        ]))
        result = self.cli("matrix-report", path, "--format", "text")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("PASS: 1", result.stdout)
        self.assertIn("MISSING: 1", result.stdout)
        self.assertIn("missing.json", result.stdout)

    def test_release_58_html_displays_ci_matrix_paths_as_text(self):
        path = self.write("matrix.json", json.dumps({"jobs": [{
            "id": "smoke", "platform": "Windows", "godot": "4.5",
            "report": "<sample>.json", "status": "MISSING",
        }]}))
        output = self.root / "matrix.html"
        result = self.cli("html-report", path, "--output", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        html = output.read_text(encoding="utf-8")
        self.assertIn(">MISSING</h2>", html)
        self.assertIn("&lt;sample&gt;.json", html)
        self.assertIn("Godot 4.5", html)

    def test_html_report_escapes_repository_text(self):
        path = self.write("review.json", json.dumps({
            "new": [{"source": "<img src=x>", "code": "TEST", "line": 2}],
            "existing": [], "resolved": [],
            "impact": [{"resource": "texture.svg", "scenes": [[{"source": "scene.tscn", "line": 6}]]}],
        }))
        output = self.root / "report.html"
        rendered = self.cli("html-report", path, "--output", output)
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        html = output.read_text(encoding="utf-8")
        self.assertIn("&lt;img", html)
        self.assertNotIn("<img", html)
        self.assertIn("scene.tscn:6", html)

    def test_apply_fix_rechecks_hash_preserves_other_edits_and_rescans(self):
        self.write("assets/player.png", b"")
        scene = self.write("scene.tscn", resource("res://assets/Player.png"))
        nearby = self.write("note.txt", "keep this edit")
        plan = self.root / "fix.json"
        preview = self.cli("suggest-fixes", self.root, "--save-plan", plan)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        original = scene.read_bytes()
        scene.write_bytes(original + b" ; other edit")
        command = ("apply-fix", self.root, plan, "--source", "scene.tscn", "--apply")
        self.assertEqual(self.cli(*command).returncode, 2)
        self.assertTrue(scene.read_bytes().endswith(b" ; other edit"))
        scene.write_bytes(original)
        self.assertEqual(self.cli(*command).returncode, 0)
        self.assertIn("res://assets/player.png", scene.read_text(encoding="utf-8"))
        self.assertEqual(nearby.read_text(encoding="utf-8"), "keep this edit")

    def test_incremental_cache_tracks_asset_changes_and_policy_invalidation(self):
        self.write("scene.tscn", resource("res://late.svg"))
        cache_path = self.base / "cache.json"
        rule_path = self.write("rules.toml", "[rules]\n")
        query = ("check", self.root, "--format", "json", "--rules", rule_path)
        self.assertEqual(self.cli(*query, "--cache", cache_path).returncode, 1)
        self.write("late.svg", b"")
        updated = self.cli(*query, "--cache", cache_path)
        self.assertEqual(updated.returncode, 0, updated.stderr)
        data = json.loads(updated.stdout)
        self.assertEqual(data.pop("incremental_cache")["hits"], 1)
        self.assertEqual(data, json.loads(self.cli(*query).stdout))
        self.write("rules.toml", '[rules]\nMISSING_RESOURCE = "warning"')
        invalidated = self.cli(*query, "--cache", cache_path)
        self.assertEqual(json.loads(invalidated.stdout)["incremental_cache"]["hits"], 0)

    def test_shards_match_full_scan_and_reject_missing_broken_and_repeated(self):
        self.write("nested/project.godot", "config_version=5")
        self.write("nested/scene.tscn", resource("res://missing.svg"))
        command = ("check-all", self.root, "--format", "json")
        full = self.cli(*command)
        one = self.write("one.json", self.cli(*command, "--shard", "1/2").stdout)
        two = self.write("two.json", self.cli(*command, "--shard", "2/2").stdout)
        merged = self.cli("merge-shards", one, two)
        self.assertEqual(merged.returncode, 1, merged.stderr)
        self.assertEqual(json.loads(merged.stdout), json.loads(full.stdout))
        self.assertEqual(self.cli("merge-shards", one).returncode, 2)
        self.assertEqual(self.cli("merge-shards", one, one).returncode, 2)
        self.write("two.json", "{bad")
        self.assertEqual(self.cli("merge-shards", one, two).returncode, 2)

    def test_missing_and_capitalization_in_file_and_folder(self):
        self.write("assets/player.png", b"")
        self.write("level.tscn", "\n".join(map(resource, [
            "res://assets/Player.png", "res://Assets/player.png", "res://assets/missing.png",
        ])))
        result = scan(self.root)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual([item.code for item in result.findings],
                         ["CASE_MISMATCH", "CASE_MISMATCH", "MISSING_RESOURCE"])
        self.assertEqual([item.found for item in result.findings[:2]], ["res://assets/player.png"] * 2)

    def test_windows_incompatible_segments_are_rejected_before_path_lookup(self):
        examples = ["missing/CON.txt", "aux/data.png", "assets/file?.png",
                    "assets/trailing.", "assets/trailing ", "assets//image.png",
                    r"assets/name\t.png", "assets/LPT¹.png"]
        self.write("scene.tscn", "\n".join(resource("res://" + name) for name in examples))
        result = scan(self.root)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual([item.code for item in result.findings], ["INVALID_PATH"] * len(examples))

    def test_case_collision_where_filesystem_permits_it(self):
        self.write("assets/player.png", b"")
        self.write("assets/PLAYER.png", b"")
        if len(list((self.root / "assets").iterdir())) < 2:
            self.skipTest("Test directory is case-insensitive")
        self.write("level.tscn", resource("res://assets/player.png"))
        item, = scan(self.root).findings
        self.assertEqual(item.code, "CASE_CONFLICT")
        self.assertIsNone(item.found)
        self.assertIn("assets/PLAYER.png", item.hint)
        self.assertIn("assets/player.png", item.hint)

    def test_absolute_paths_are_platform_independent(self):
        paths = [r"C:\\Users\\DemoAuthor\\icon.png", r"\\\\demo-host\\share\\icon.png",
                 "/home/demo-author/icon.png", "//demo-host/share/icon.png"]
        self.write("scene.tscn", "\n".join(map(resource, paths)))
        result = scan(self.root)
        self.assertEqual([item.code for item in result.findings], ["MACHINE_PATH"] * len(paths))
        self.assertEqual([item.reference for item in result.findings], paths)

    def test_crlf_unicode_spaces_comments_and_quoted_decoys(self):
        self.write("żółte tło/obraz ; #.png", b"")
        self.write("scena główna.tscn", "\r\n".join([
            '  ; [ext_resource path="res://missing.png"]',
            'text = "[ext_resource path=\\"res://missing.png\\"]"',
            '[ext_resource type="path=res://decoy.png" id="1" '
            'path="res://żółte tło/obraz ; #.png"] ; path="res://missing.png"',
        ]))
        self.write("project.godot", "\r\n".join([
            "[application] ; app settings", 'run/main_scene="res://scena główna.tscn" ; a comment',
            '; config/icon="res://missing.png"', "[other]", 'config/icon="res://missing.png"',
        ]))
        result = scan(self.root)
        self.assertEqual((result.exit_code, result.references_checked), (0, 2))
        self.assertEqual(result.findings, [])

    def test_escape_directory_target_and_excluded_metadata(self):
        self.write(".godot/ignored.tscn", resource("res://missing.png"))
        self.write(".git/ignored.tres", resource("res://missing.png"))
        self.write("assets/player.png", b"")
        self.write("scene.tscn", "\n".join(map(resource, [
            "res://assets/../../outside.png", "res://assets", "res://assets/./player.png",
        ])))
        result = scan(self.root)
        self.assertEqual(result.files_scanned, 2)
        self.assertEqual([item.code for item in result.findings],
                         ["SKIPPED_DIRECTORY", "SKIPPED_DIRECTORY", "OUTSIDE_PROJECT", "NOT_FILE"])

    def test_links_or_windows_junctions_are_never_followed(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "ignored.tscn").write_text(resource("res://missing.png"), encoding="utf-8")
        link = self.root / "linked"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)],
                           capture_output=True, check=True)
        self.write("scene.tscn", resource("res://linked/ignored.tscn"))
        result = scan(self.root)
        self.assertEqual(result.files_scanned, 2)
        self.assertEqual([item.code for item in result.findings],
                         ["SKIPPED_REDIRECTION", "REDIRECTED_RESOURCE"])

    def test_errors_keep_available_findings_and_order_and_preserve_sources(self):
        missing = resource("res://missing.png")
        self.write("z-invalid.tres", b"; a comment\r\n\xff")
        self.write("a-scene.tscn", '[ext_resource path="unterminated]\r\n' + missing)
        self.write("b-scene.tscn", missing)
        snapshot = {path: path.read_bytes() for path in self.root.iterdir()}
        report_path = self.base / "artifacts" / "report.json"
        run = self.cli("check", self.root, "--report", report_path)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("ERROR", run.stdout)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["schema_version"], 4)
        self.assertEqual(report["exit_code"], 2)
        self.assertEqual(report["scope"]["engine"], "Godot 4")
        self.assertEqual(report["counts"], dict(files_scanned=3, references_checked=2,
                                               problems=4, out_of_scope=0))
        self.assertEqual([(item["source"], item["line"], item["code"]) for item in report["findings"]],
                         [("a-scene.tscn", 1, "PARSE_ERROR"),
                          ("a-scene.tscn", 2, "MISSING_RESOURCE"),
                          ("b-scene.tscn", 1, "MISSING_RESOURCE"),
                          ("z-invalid.tres", 2, "READ_ERROR")])
        self.assertEqual({path: path.read_bytes() for path in self.root.iterdir()}, snapshot)

    def test_json_stdout_matches_saved_report_and_keeps_scan_exit_code(self):
        self.write("scena główna.tscn", resource("res://brakujący.png"))
        report_path = self.base / "report.json"
        run = self.cli("check", self.root, "--format", "json", "--report", report_path)
        self.assertEqual(run.returncode, 1, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result, json.loads(report_path.read_text(encoding="utf-8")))
        self.assertEqual(result["findings"][0]["source"], "scena główna.tscn")
        self.assertEqual(result["findings"][0]["reference"], "res://brakujący.png")

        rejected = self.cli("check", self.root, "--format", "json", "--report", report_path)
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(json.loads(rejected.stdout), result)
        self.assertIn("REPORT_ERROR", rejected.stderr)

    def test_github_annotations_use_workspace_paths_and_keep_exit_code(self):
        source = "level,100%.tscn"
        self.write(source, '[ext_resource path="uid://only"]\n' + resource("res://missing.png"))
        run = self.cli("check", self.root, "--format", "github")
        self.assertEqual(run.returncode, 1, run.stderr)
        path = f"{self.root.name}/level%2C100%25.tscn"
        self.assertIn(f"::notice file={path},line=1,title=UID_ONLY::", run.stdout)
        self.assertIn(f"::error file={path},line=2,title=MISSING_RESOURCE::", run.stdout)
        self.assertIn("FAIL", run.stdout)

    def test_annotation_escaping_preserves_literal_percent_and_command_boundaries(self):
        self.assertEqual(escape_annotation("a%0A\r\n::x"), "a%250A%0D%0A::x")
        self.assertEqual(escape_annotation("a:,", property_value=True), "a%3A%2C")

    def test_exit_codes_and_report_cannot_overwrite_source(self):
        run = self.cli("check", self.root)
        self.assertEqual(run.returncode, 0)
        self.assertIn("No supported resource references were found.", run.stdout)
        scene = self.write("scene.tscn", resource("res://missing.png"))
        before = scene.read_bytes()
        self.assertEqual(self.cli("check", self.root).returncode, 1)
        rejected = self.cli("check", self.root, "--report", scene)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("REPORT_ERROR", rejected.stderr)
        self.assertEqual(scene.read_bytes(), before)
        self.assertEqual(self.cli("check", self.base).returncode, 2)
        self.assertEqual(self.cli().returncode, 2)
        self.assertIn(__version__, self.cli("--version").stdout)


if __name__ == "__main__":
    unittest.main()
