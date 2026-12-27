import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest.mock import patch

from fixture_doctor.cli import main
from fixture_doctor.review import repository_project, review

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from clone_demo import TEXTURE, git
from review_demo import create_demo, scene


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project, self.base, self.failed_commit, self.passed = create_demo(self.root)

    def commit(self):
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "Update test fixture")
        return git(self.root, "rev-parse", "HEAD")

    @unittest.skipUnless(os.name == "nt", "Windows junctions")
    def test_repository_project_resolves_alias_with_missing_subdirectory(self):
        with tempfile.TemporaryDirectory() as temporary:
            alias = Path(temporary) / "short"
            subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(self.root)],
                check=True,
                capture_output=True,
            )
            try:
                # The project can be present in Git even when it is absent from the checkout.
                project = alias / "examples" / "RemovedProject"
                response = os.fsencode(str(self.root.resolve()) + "\n")
                with patch("fixture_doctor.review.run_git", return_value=response):
                    repository, relative = repository_project(project)
                self.assertEqual(repository, self.root.resolve())
                self.assertEqual(relative, PurePosixPath("examples/RemovedProject"))
                self.assertFalse(project.exists())
            finally:
                alias.rmdir()

    def test_repository_project_rejects_path_outside_git_root(self):
        with tempfile.TemporaryDirectory() as external:
            response = os.fsencode(str(self.root.resolve()) + "\n")
            with patch("fixture_doctor.review.run_git", return_value=response):
                with self.assertRaises(ValueError):
                    repository_project(Path(external) / "RemovedProject")

    def test_committed_uid_sidecar_tracks_resource_rename_without_cache(self):
        script = self.project / "assets/helper.gd"
        script.write_text("extends Node\n", encoding="utf-8")
        sidecar = script.with_suffix(".gd.uid")
        sidecar.write_text("uid://example\n", encoding="utf-8")
        scene_path = self.project / "scenes/uid.tscn"
        scene_path.write_text('[ext_resource path="res://assets/helper.gd" uid="uid://example"]\n'
                              '[ext_resource path="res://assets/hospital_wall.svg" uid="uid://unknown"]\n',
                              encoding="utf-8")
        base = self.commit()
        script.rename(script.with_name("renamed.gd"))
        sidecar.rename(sidecar.with_name("renamed.gd.uid"))
        head = self.commit()
        self.assertFalse((self.project / ".godot").exists())
        result = review(self.project, base, head)
        self.assertEqual([item["status"] for item in result["scans"]["base"]["uid_checks"]],
                         ["match", "insufficient_data"])
        self.assertEqual([item["status"] for item in result["scans"]["head"]["uid_checks"]],
                         ["conflict", "insufficient_data"])
        self.assertEqual(result["scans"]["head"]["uid_checks"][0]["uid_paths"], ["res://assets/renamed.gd"])
        self.assertIn("UID_CONFLICT", [item["code"] for item in result["new"]])

    def test_impact_follows_unchanged_scene_and_keeps_duplicate_reference_lines(self):
        main_scene = self.project / "main.tscn"
        main_scene.write_text(scene("res://scenes/hospital.tscn"), encoding="utf-8")
        hospital = self.project / "scenes/hospital.tscn"
        original = hospital.read_text(encoding="utf-8")
        duplicate = '[ext_resource path="res://assets/hospital_wall.svg" id="2_duplicate"]\n'
        hospital.write_text(original + duplicate, encoding="utf-8")
        base = self.commit()
        hospital.write_text("; Shifts source lines\n" + original + duplicate, encoding="utf-8")
        git(self.root, "mv", "examples/platformer/assets/hospital_wall.svg",
            "examples/platformer/assets/renamed_wall.svg")
        head = self.commit()
        result = review(self.project, base, head)
        self.assertEqual(result["schema_version"], 4)
        self.assertEqual((result["counts"]["new"], result["counts"]["existing"]), (2, 1))
        impact, = result["impact"]
        self.assertEqual(impact["resource"], "assets/hospital_wall.svg")
        self.assertEqual(len({edge["line"] for edge in impact["direct"]}), 2)
        main_chain = next(chain for chain in impact["scenes"] if chain[0]["source"] == "main.tscn")
        self.assertEqual([edge["target"] for edge in main_chain],
                         ["scenes/hospital.tscn", "assets/hospital_wall.svg"])
        self.assertEqual(git(self.root, "diff", "--name-only", base, head, "--",
                             "examples/platformer/main.tscn"), "")

    def test_review_from_fetched_objects_without_worktree_checkout(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary)
            git(data, "init")
            git(data, "fetch", "--no-tags", "--depth=2", self.root.resolve().as_uri(), self.failed_commit)
            project = data / "examples/platformer"
            self.assertFalse(project.exists())
            result = review(project, self.base, self.failed_commit)
            self.assertTrue(result["complete"], result)
            self.assertEqual((result["base_commit"], result["head_commit"]),
                             (self.base, self.failed_commit))
            self.assertEqual(result["counts"]["new"], 1)
            self.assertFalse(project.exists())

    def test_review_cache_preserves_complete_report(self):
        cached = review(self.project, self.base, self.failed_commit)
        uncached = review(self.project, self.base, self.failed_commit, use_cache=False)
        self.assertEqual(cached, uncached)

    def test_unavailable_gitlink_explains_unverified_reference(self):
        source = self.project / "scenes/submodule.tscn"
        source.write_text(scene("res://vendor/texture.svg"), encoding="utf-8")
        git(self.root, "add", ".")
        git(self.root, "update-index", "--add", "--cacheinfo",
            f"160000,{self.base},examples/platformer/vendor")
        git(self.root, "commit", "-m", "Record a submodule pointer without a checkout")
        report = review(self.project, self.passed, "HEAD")
        related = [item for item in report["out_of_scope"]["head"]
                   if item["code"] == "SUBMODULE_UNAVAILABLE"]
        self.assertEqual(len(related), 1, report)
        self.assertEqual(related[0]["certainty"], "unverified")
        self.assertIn("without its contents", related[0]["hint"])
        self.assertEqual(report["counts"]["new"], 0)

    @unittest.skipUnless(os.name == "nt", "Windows DOS aliases")
    def test_repository_project_resolves_a_real_dos_short_name(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            full = directory / "Runner Administrator"
            full.mkdir()
            git(full, "init", "-b", "main")
            try:
                alias = subprocess.run(["fsutil.exe", "file", "setshortname", str(full), "RUNNER~1"],
                                       capture_output=True, check=False)
            except FileNotFoundError:
                self.skipTest("fsutil is not installed")
            if alias.returncode:
                self.skipTest("The filesystem or current permissions prevent assigning a DOS alias")
            project = directory / "RUNNER~1" / "removed"
            self.assertFalse(project.exists())
            root, relative = repository_project(project)
            self.assertEqual(root, full.resolve())
            self.assertEqual(relative, PurePosixPath("removed"))

    def test_merge_and_restoration(self):
        self.assertEqual(git(self.root, "rev-parse", self.failed_commit + "^1"), self.base)
        self.assertEqual(git(self.root, "diff", "--name-only", self.base, self.failed_commit, "--",
                             "examples/platformer/scenes/hospital.tscn"), "")
        failed = review(self.project, self.base, self.failed_commit)
        self.assertEqual(failed["exit_code"], 1, failed)
        self.assertEqual(failed["counts"], dict(new=1, existing=1, resolved=0, out_of_scope=0))
        self.assertEqual(failed["new"][0]["reference"], "res://assets/hospital_wall.svg")
        self.assertIn("Present in base", failed["new"][0]["comparison_hint"])
        existing = failed["existing"][0]
        self.assertEqual((existing["base_line"], existing["line"]), (3, 5))
        passed = review(self.project, self.base, "main")
        self.assertEqual((passed["exit_code"], passed["head_commit"]), (0, self.passed))
        self.assertEqual(passed["counts"]["existing"], 1)

    def test_dirty_worktree_and_index_are_ignored_and_preserved(self):
        before = review(self.project, self.base, self.failed_commit)
        scene_path = self.project / "scenes/hospital.tscn"
        scene_path.write_text(scene("res://different.svg"), encoding="utf-8")
        git(self.root, "add", ".")
        scene_path.write_text(scene("res://unstaged.svg"), encoding="utf-8")
        (self.project / "untracked.tscn").write_text(scene("res://outside.svg"), encoding="utf-8")
        index = (self.root / ".git/index").read_bytes()
        status = git(self.root, "status", "--short")
        self.assertEqual(review(self.project, self.base, self.failed_commit), before)
        self.assertEqual((self.root / ".git/index").read_bytes(), index)
        self.assertEqual(git(self.root, "status", "--short"), status)

    def test_case_only_asset_rename_and_resolved(self):
        texture = "examples/platformer/assets/hospital_wall.svg"
        temporary = "examples/platformer/assets/moving.svg"
        git(self.root, "mv", texture, temporary)
        git(self.root, "mv", temporary, texture.replace("hospital_wall", "Hospital_wall"))
        (self.project / "assets/legacy.svg").write_text(TEXTURE, encoding="utf-8")
        result = review(self.project, self.base, self.commit())
        self.assertEqual([item["code"] for item in result["new"]], ["CASE_MISMATCH"])
        self.assertEqual([item["reference"] for item in result["resolved"]], ["res://assets/legacy.svg"])

    def test_duplicates_and_other_references(self):
        path = self.project / "scenes/laboratory.tscn"
        with path.open("a", encoding="utf-8") as file:
            file.write('[ext_resource type="Texture2D" path="res://assets/legacy.svg" id="2_duplicate"]\n')
        (self.project / "scenes/annex.tscn").write_text(scene("res://assets/hospital_wall.svg"), encoding="utf-8")
        (self.project / "assets/hospital_wall.svg").unlink()
        result = review(self.project, self.base, self.commit())
        self.assertEqual(result["counts"]["existing"], 1)
        self.assertEqual(result["counts"]["new"], 3)
        new_legacy = [item for item in result["new"] if item["reference"].endswith("legacy.svg")]
        self.assertEqual(len(new_legacy), 1)
        linked = [item for item in result["new"] if item["source"] == "scenes/hospital.tscn"]
        self.assertEqual(linked[0]["also_referenced_by"], ["scenes/annex.tscn"])

    def test_unambiguous_rename(self):
        git(self.root, "mv", "examples/platformer/scenes/laboratory.tscn",
            "examples/platformer/scenes/relocated.tscn")
        result = review(self.project, self.passed, self.commit())
        self.assertEqual(result["exit_code"], 0, result)
        self.assertEqual(result["renames"], {"scenes/laboratory.tscn": "scenes/relocated.tscn"})
        existing = result["existing"][0]
        self.assertEqual((existing["base_source"], existing["source"]),
                         ("scenes/laboratory.tscn", "scenes/relocated.tscn"))

    def test_single_edited_rename(self):
        source = self.project / "scenes/laboratory.tscn"
        target = self.project / "scenes/relocated.tscn"
        source.rename(target)
        target.write_text("; Edited during move\n" + target.read_text(encoding="utf-8"), encoding="utf-8")
        result = review(self.project, self.passed, self.commit())
        self.assertEqual(result["exit_code"], 0, result)
        self.assertEqual(result["renames"], {"scenes/laboratory.tscn": "scenes/relocated.tscn"})

    def test_case_colliding_git_entries_without_checkout(self):
        path = "examples/platformer/assets/hospital_wall.svg"
        oid = git(self.root, "rev-parse", f"HEAD:{path}")
        git(self.root, "-c", "core.ignorecase=false", "update-index", "--add", "--cacheinfo",
            f"100644,{oid},{path.replace('hospital_wall', 'Hospital_wall')}")
        git(self.root, "commit", "-m", "Record two differently cased entries")
        self.assertNotIn("Hospital_wall.svg", [entry.name for entry in (self.project / "assets").iterdir()])
        result = review(self.project, self.passed, "HEAD")
        self.assertEqual(result["exit_code"], 1, result)
        self.assertEqual([item["code"] for item in result["new"]], ["CASE_CONFLICT"])

    def test_ambiguous_identical_renames(self):
        scenes = self.project / "scenes"
        (scenes / "copy.tscn").write_bytes((scenes / "laboratory.tscn").read_bytes())
        base = self.commit()
        (scenes / "copy.tscn").rename(scenes / "moved-copy.tscn")
        (scenes / "laboratory.tscn").rename(scenes / "moved-lab.tscn")
        result = review(self.project, base, self.commit())
        self.assertEqual(result["renames"], {})
        self.assertEqual(result["counts"]["new"], 2)
        self.assertEqual(result["limitations"][0]["code"], "UNCONFIRMED_RENAMES")

    def test_release_61_reports_partial_coverage_and_preserves_known_findings(self):
        missing = review(self.project, "nonexistent-ref", self.passed)
        self.assertEqual(missing["diagnostics"][0]["code"], "COMMIT_UNAVAILABLE")
        self.assertEqual(missing["diagnostics"][0]["side"], "base")
        self.assertEqual(missing["coverage"]["base"]["status"], "unavailable")
        self.assertEqual(missing["coverage"]["head"]["confirmed_problem_count"], 1)

        extra = self.project / "extra.tres"
        extra.write_text('[ext_resource type="Texture2D" uid="uid://unchecked" id="1_ok"]\n'
                         '[ext_resource type="Texture2D" path=noquote id="2_bad"]\n', encoding="utf-8")
        partial = review(self.project, self.base, self.commit())
        self.assertEqual(partial["diagnostics"][0]["code"], "SOURCE_SCAN_INCOMPLETE")
        self.assertEqual(partial["coverage"]["head"]["status"], "partial")
        self.assertEqual(partial["coverage"]["head"]["out_of_scope_count"], 1)
        self.assertEqual(partial["counts"]["existing"], 1)

    def test_release_62_unicode_project_paths_keep_exact_git_spelling(self):
        old = self.project
        project = old.with_name("Zażółć Demo")
        old.rename(project)
        asset = project / "assets" / "Łódź texture.svg"
        asset.write_text(TEXTURE, encoding="utf-8")
        source = project / "scenes" / "Scène café.tscn"
        source.write_text(scene("res://assets/Łódź texture.svg"), encoding="utf-8")
        base = self.commit()
        source.write_text(scene("res://assets/łódź texture.svg"), encoding="utf-8")
        head = self.commit()
        result = review(project, base, head)
        self.assertEqual(result["project_dir"], "examples/Zażółć Demo")
        self.assertEqual(result["head_commit"], head)
        self.assertTrue(result["complete"], result)
        problem, = result["new"]
        self.assertEqual((problem["code"], problem["source"], problem["found"]),
                         ("CASE_MISMATCH", "scenes/Scène café.tscn", "res://assets/Łódź texture.svg"))

    def test_release_77_validates_pr_report_and_dependency_edges(self):
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            self.skipTest("Install jsonschema to validate the packaged schema.")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["report-schema", "review-pr"]), 0)
        validator = Draft202012Validator(json.loads(output.getvalue()))
        for base, head in ((self.base, self.failed_commit), ("missing-ref", self.passed)):
            with self.subTest(base=base):
                validator.validate(review(self.project, base, head))

    def test_release_83_same_commit_reuses_tree_without_changing_report(self):
        import fixture_doctor.review as review_module
        with patch.object(review_module, "CommitTree", wraps=review_module.CommitTree) as constructor:
            cached = review(self.project, self.base, self.base)
            self.assertEqual(constructor.call_count, 1)
        with patch.object(review_module, "CommitTree", wraps=review_module.CommitTree) as constructor:
            uncached = review(self.project, self.base, self.base, use_cache=False)
            self.assertEqual(constructor.call_count, 2)
        self.assertEqual(cached, uncached)

    def test_missing_commit_keeps_available_scan(self):
        result = review(self.project, "nonexistent-ref", self.passed)
        self.assertEqual(result["exit_code"], 2)
        self.assertIsNone(result["base_commit"])
        self.assertEqual(result["head_commit"], self.passed)
        self.assertEqual(len(result["scans"]["head"]["observed_problems"]), 1)
        self.assertFalse(result["complete"])

    def test_parse_error_and_scope_keep_partial_results(self):
        file = self.project / "extra.tres"
        file.write_text('[ext_resource type="Texture2D" uid="uid://notchecked" id="1_ok"]\n'
                        '[ext_resource type="Texture2D" path=noquote id="2_bad"]\n', encoding="utf-8")
        result = review(self.project, self.base, self.commit())
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["out_of_scope"]["head"][0]["code"], "UID_ONLY")
        self.assertEqual(result["scans"]["head"]["errors"][0]["code"], "PARSE_ERROR")
        self.assertEqual(result["counts"]["existing"], 1)

    def test_github_output_keeps_failed_report_and_uses_merge_commits(self):
        summary = self.root / "summary.md"
        report = self.root / "report.json"
        with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                code = main(["review-pr", str(self.project), "--base", self.base, "--head", self.failed_commit,
                             "--format", "github", "--report", str(report)])
        self.assertEqual(code, 1)
        self.assertIn("::error title=MISSING_RESOURCE,file=examples/platformer/scenes/hospital.tscn,line=3::",
                      output.getvalue())
        published = json.loads(report.read_bytes())
        self.assertEqual(published["exit_code"], 1)
        self.assertEqual(published["head_commit"], self.failed_commit)
        self.assertIn(self.base, summary.read_text(encoding="utf-8"))
        self.assertIn(self.failed_commit, summary.read_text(encoding="utf-8"))
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/review-pr.yml").read_text()
        for snippet in ("on: pull_request", "contents: read", "vars.FIXTURE_DOCTOR_COMMIT",
                        "BASE_SHA: ${{ github.event.pull_request.base.sha }}", "MERGE_SHA: ${{ github.sha }}",
                        "--depth=2", "PR_HEAD_SHA", "if: always()", "actions/upload-artifact",
                        '--base "$BASE_SHA" --head "$MERGE_SHA"'):
            self.assertIn(snippet, workflow)
