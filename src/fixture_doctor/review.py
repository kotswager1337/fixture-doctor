import json
import os
import subprocess
from collections import defaultdict, deque
from dataclasses import asdict
from pathlib import Path, PurePosixPath

from . import __version__
from .git_tree import CommitTree, GitError, TreePath, resolve_commit, run_git
from .graph import dependency_chains, describe_edge, resource_name
from .scan import decode_path, SCOPE, check_reference, scan


def add_command(commands):
    review = commands.add_parser("review-pr", help="Compare static Godot findings from two Git commits")
    review.add_argument("project", type=Path, help="Project directory inside a Git working tree")
    review.add_argument("--base", required=True, help="Base commit or ref")
    review.add_argument("--head", required=True, help="Checked commit or ref")
    review.add_argument("--report", type=Path, help="Write a JSON report to a new file")
    review.add_argument("--format", choices=("text", "github"), default="text",
                        help="Output format (default: text)")


def repository_project(project):
    project = Path(project).resolve(strict=False)
    cwd = next(path for path in (project, *project.parents) if path.is_dir())
    response = run_git(cwd, "rev-parse", "--show-toplevel", failure="Choose a project inside a Git working tree.")
    repository = Path(os.fsdecode(response.rstrip(b"\n").removesuffix(b"\r"))).resolve(strict=False)
    return repository, PurePosixPath(project.relative_to(repository).as_posix())


def rename_sources(repository, project, base, head, trees):
    old, new = (tree.sources for tree in trees)
    removed = {path: old[path] for path in old.keys() - new.keys()}
    added = {path: new[path] for path in new.keys() - old.keys()}
    if not removed or not added:
        return {}, []
    args = ["--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv",
            "--name-status", "-z", "--diff-filter=R", "--find-renames=50%", base, head]
    if project.parts:
        args.extend(("--", project.as_posix()))
    fields = iter(run_git(repository, *args).split(b"\0")[:-1])
    candidates = {}
    for _status in fields:
        source = PurePosixPath(next(fields).decode("utf-8", errors="surrogateescape"))
        destination = PurePosixPath(next(fields).decode("utf-8", errors="surrogateescape"))
        source = source.relative_to(project).as_posix()
        destination = destination.relative_to(project).as_posix()
        if source in removed and destination in added:
            candidates[source] = destination

    by_old_oid = defaultdict(list)
    by_new_oid = defaultdict(list)
    for path, oid in removed.items():
        by_old_oid[oid].append(path)
    for path, oid in added.items():
        by_new_oid[oid].append(path)
    matches = {
        source: target for source, target in candidates.items()
        if removed[source] == added[target]
        and len(by_old_oid[removed[source]]) == len(by_new_oid[added[target]]) == 1
    }
    remaining_old = sorted(removed.keys() - matches.keys())
    remaining_new = sorted(added.keys() - set(matches.values()))
    if len(remaining_old) == len(remaining_new) == 1:
        source, target = remaining_old[0], remaining_new[0]
        if candidates.get(source) == target:
            matches[source] = target
            return matches, []
    if remaining_old and remaining_new:
        return matches, [{
            "code": "UNCONFIRMED_RENAMES",
            "message": "Git did not establish a unique mapping for these source paths. Findings match by path.",
            "removed_sources": remaining_old, "added_sources": remaining_new,
        }]
    return matches, []


def findings_by_group(base, head, renames, base_root):
    prior = defaultdict(deque)
    for item in base:
        source = renames.get(item.source, item.source)
        prior[item.code, source, item.reference].append(item)
    groups = {"new": [], "existing": [], "resolved": []}
    by_reference = defaultdict(set)
    base_resources = {}
    for item in head:
        key = item.code, item.source, item.reference
        record = asdict(item)
        if prior[key]:
            old = prior[key].popleft()
            record.update(base_source=old.source, base_line=old.line)
            groups["existing"].append(record)
            continue
        if item.code == "MISSING_RESOURCE":
            reference = item.reference
            if reference not in base_resources:
                diagnostics = []
                checked = check_reference(base_root, reference.removeprefix("*"),
                                          lambda *args, **kwargs: diagnostics.append(args))
                base_resources[reference] = checked and not diagnostics
            if base_resources[reference]:
                record["comparison_hint"] = "Present in base commit, missing in checked commit."
            by_reference[reference].add(item.source)
        groups["new"].append(record)
    for item in groups["new"]:
        if item["code"] == "MISSING_RESOURCE":
            item["also_referenced_by"] = sorted(by_reference[item["reference"]] - {item["source"]})
    groups["resolved"] = [asdict(item) for remaining in prior.values() for item in remaining]
    groups["resolved"].sort(key=lambda item: (item["source"], item["line"], item["code"]))
    return groups


def resource_impact(findings, references, base_root):
    targets = {}
    for item in findings:
        if item["code"] not in {"MISSING_RESOURCE", "CASE_MISMATCH"}:
            continue
        path = decode_path(item["reference"].removeprefix("*"))
        try:
            target = resource_name(path)
        except ValueError:
            continue
        if target in targets or not path.startswith("res://"):
            continue
        base_findings = []
        checked = check_reference(base_root, item["reference"].removeprefix("*"),
                                  lambda *args, **kwargs: base_findings.append(args))
        if checked and not base_findings:
            targets[target] = "case_changed" if item["code"] == "CASE_MISMATCH" else "path_missing"

    impact = []
    for target, change in sorted(targets.items()):
        direct = sorted((edge for edge in references if edge.target == target),
                        key=lambda edge: (edge.source, edge.line))
        scenes = [chain for chain in dependency_chains(references, target)
                  if chain[0].source.lower().endswith(".tscn")]
        impact.append({"resource": target, "change": change, "direct": [describe_edge(edge) for edge in direct],
                       "scenes": [[describe_edge(edge) for edge in chain] for chain in scenes]})
    return impact


def review(project, base, head, *, use_cache=True):
    report = {
        "schema_version": 4, "tool_version": __version__, "project_dir": None,
        "base_commit": None, "head_commit": None, "requested_base": base, "requested_head": head,
        "scope": {
            **SCOPE,
            "input": "committed Git trees", "expands_submodules": False, "loads_lfs_objects": False,
        },
        "new": [], "existing": [], "resolved": [], "out_of_scope": {"base": [], "head": []},
        "scans": {}, "impact": [], "renames": {}, "limitations": [], "errors": [], "diagnostics": [],
    }
    blobs = {} if use_cache else None
    declarations = {} if use_cache else None
    errors = report["errors"]
    diagnostics = report["diagnostics"]

    def record_incomplete(code, message, side=None):
        errors.append(message)
        diagnostics.append({"code": code, "side": side, "message": message})

    trees, roots, problems, references = {}, {}, {}, {}
    shared_trees = {}
    try:
        repository, path = repository_project(project)
    except (GitError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        record_incomplete("REPOSITORY_UNAVAILABLE", str(error))
    else:
        report["project_dir"] = path.as_posix()
        for side, ref in (("base", base), ("head", head)):
            try:
                commit = resolve_commit(run_git, repository, ref)
            except (GitError, OSError, ValueError, subprocess.TimeoutExpired) as error:
                record_incomplete("COMMIT_UNAVAILABLE", f"{side}: {error}", side)
                continue
            report[f"{side}_commit"] = commit
            try:
                tree = shared_trees.get(commit) if use_cache else None
                if tree is None:
                    tree = CommitTree(repository, commit, path, blob_cache=blobs)
                    if use_cache and not tree.read_error:
                        shared_trees[commit] = tree
                trees[side] = tree
                root = roots[side] = TreePath(tree, path)
                result = scan(root, use_cache=use_cache, parse_cache=declarations)
                references[side] = result.references
                problems[side] = [item for item in result.findings if item.severity == "problem"]
                incomplete = [asdict(item) for item in result.findings if item.severity == "error"]
                report["scans"][side] = {
                    "files_scanned": result.files_scanned, "references_checked": result.references_checked,
                    "uid_checks": result.uid_checks, "errors": incomplete, "observed_problems": [asdict(item) for item in problems[side]],
                }
                report["out_of_scope"][side] = [asdict(item) for item in result.findings if item.severity == "scope"]
                if incomplete or tree.read_error:
                    detail = tree.read_error or f"{len(incomplete)} scan diagnostic(s)."
                    code = "GIT_BLOB_READ_FAILED" if tree.read_error else "SOURCE_SCAN_INCOMPLETE"
                    record_incomplete(code, f"{side}: static analysis incomplete. {detail}", side)
            except (GitError, OSError, ValueError, subprocess.TimeoutExpired) as error:
                record_incomplete("TREE_SCAN_FAILED", f"{side}: {error}", side)
        if len(problems) == 2:
            try:
                if report["base_commit"] == report["head_commit"]:
                    renames, limitations = {}, []
                else:
                    renames, limitations = rename_sources(repository, path, report["base_commit"], report["head_commit"],
                                                           (trees["base"], trees["head"]))
                report.update(renames=renames, limitations=limitations)
            except (GitError, OSError, subprocess.TimeoutExpired) as error:
                record_incomplete("RENAME_INSPECTION_FAILED", f"Could not inspect Git rename information. {error}")
            report.update(findings_by_group(problems["base"], problems["head"], report["renames"], roots["base"]))
            report["impact"] = resource_impact(report["new"], references["head"], roots["base"])
    report["coverage"] = {
        side: {
            "status": ("unavailable" if side not in report["scans"] else
                       "partial" if any(item["side"] == side for item in diagnostics) else "complete"),
            "confirmed_problem_count": len(problems.get(side, [])),
            "out_of_scope_count": len(report["out_of_scope"][side]),
        }
        for side in ("base", "head")
    }
    report["counts"] = {name: len(report[name]) for name in ("new", "existing", "resolved")}
    report["counts"]["out_of_scope"] = sum(map(len, report["out_of_scope"].values()))
    code = 2 if errors else int(bool(report["new"]))
    report.update(exit_code=code, status=("PASS", "FAIL", "ERROR")[code], complete=not errors)
    return report


def print_text(report, safe):
    for impact in report["impact"]:
        for chain in impact["scenes"]:
            path = " -> ".join([f"{edge['source']}:{edge['line']}" for edge in chain] + [impact["resource"]])
            print(f"IMPACT  {safe(path)}")
    for item in report["new"]:
        print(f"NEW  {item['code']}  {safe(item['source'])}:{item['line']}")
        print(f"  Resource: {safe(item['reference'])}")
        print(f"  {safe(item['hint'])}")
        if item.get("comparison_hint"):
            print(f"  {item['comparison_hint']}")
        if item.get("also_referenced_by"):
            print("  Also referenced by: " + ", ".join(map(safe, item["also_referenced_by"])))
    for group in ("existing", "resolved"):
        for item in report[group]:
            print(f"{group.upper()}  {item['code']}  {safe(item['source'])}:{item['line']}  {safe(item['reference'])}")
    for limitation in report["limitations"]:
        print(f"LIMITATION  {limitation['message']}")
    for side, scan_result in report["scans"].items():
        for item in scan_result["errors"]:
            print(f"ERROR  {side} {item['code']}  {safe(item['source'])}:{item['line']}  {safe(item['hint'])}")
    for error in report["errors"]:
        print(f"ERROR  {safe(error)}")
    base, head = report["base_commit"], report["head_commit"]
    print(f"Base {base or '(unresolved)'} | Head {head or '(unresolved)'}")
    counts = report["counts"]
    print(f"{report['status']}  NEW {counts['new']} | EXISTING {counts['existing']} | "
          f"RESOLVED {counts['resolved']} | OUT OF SCOPE {counts['out_of_scope']}")


def print_github(report, escape_annotation):
    def annotate(level, fields, message):
        print(f"::{level} {fields}::{escape_annotation(message)}")

    for item in report["new"]:
        file = (PurePosixPath(report["project_dir"]) / item["source"]).as_posix()
        fields = f"title={item['code']},file={escape_annotation(file, property_value=True)},line={item['line']}"
        annotate("error", fields, f"{item['reference']} | {item['hint']}")
    for error in report["errors"]:
        annotate("error", "title=Fixture Doctor review incomplete", error)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        base, head = report["base_commit"], report["head_commit"]
        counts = report["counts"]
        with Path(summary).open("a", encoding="utf-8") as file:
            file.write(f"## Fixture Doctor PR review · {report['status']}\n\n"
                       f"- Base: `{base or 'unresolved'}`\n- Checked: `{head or 'unresolved'}`\n"
                       f"- NEW: {counts['new']} · EXISTING: {counts['existing']} · RESOLVED: {counts['resolved']}\n")
            if report["errors"]:
                file.write("- Comparison incomplete. See the job log and JSON report for details.\n")


def safe_text(value):
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in value)


def run_cli(args, escape_annotation):
    report = review(args.project, args.base, args.head)
    if args.report is not None:
        try:
            if os.name == "nt" and ":" in args.report.name:
                raise ValueError("Choose a regular file without an alternate data stream.")
            args.report.parent.mkdir(parents=True, exist_ok=True)
            with args.report.open("x", encoding="utf-8", newline="\n") as stream:
                json.dump(report, stream, ensure_ascii=True, indent=2)
                stream.write("\n")
        except (OSError, ValueError) as error:
            report.update(exit_code=2, status="ERROR")
            report["errors"].append(f"Could not write JSON report: {error}")
    print_text(report, safe_text)
    if args.format == "github":
        try:
            print_github(report, lambda value, **kw: escape_annotation(
                value.encode("utf-8", "backslashreplace").decode("utf-8").replace("\x1b", "\\x1b"), **kw))
        except OSError as error:
            print(f"ERROR  Could not write GitHub summary: {safe_text(str(error))}")
            return 2
    return report["exit_code"]
