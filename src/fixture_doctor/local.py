import json
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath

from .git_tree import CommitTree, GitError, resolve_commit, run_git
from .review import repository_project
from .scan import check_reference, scan


def ignore_rules(repository, paths):
    if not paths:
        return {}
    encoded = b"".join(path.encode("utf-8", errors="surrogateescape") + b"\0" for path in paths)
    response = subprocess.run(
        ["git", "--no-replace-objects", "check-ignore", "-v", "-z", "--stdin"], cwd=repository,
        input=encoded, capture_output=True, timeout=120, env=dict(os.environ),
    )
    if response.returncode not in (0, 1):
        raise GitError(response.stderr.decode("utf-8", errors="replace").strip())
    fields = response.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    if len(fields) % 4 != 1:
        raise GitError("Invalid response while reading ignore rules.")
    return {path: {"file": source, "line": line, "pattern": pattern}
            for source, line, pattern, path in zip(fields[::4], fields[1::4], fields[2::4], fields[3::4])
            if not pattern.startswith("!")}


def compare(project, ref):
    repository, project_dir = repository_project(project)
    commit = resolve_commit(run_git, repository, ref)
    tree = CommitTree(repository, commit, project_dir, read_sources=False)
    root = repository / project_dir
    result = scan(root)
    index = {name.decode("utf-8", errors="surrogateescape")
             for name in run_git(repository, "ls-files", "-z", "--cached").split(b"\0")}
    paths = {}
    for edge in result.references:
        target = PurePosixPath(edge.target)
        git_path = project_dir / target
        if git_path not in tree.entries:
            paths.setdefault(git_path.as_posix(), []).append(edge)
    local_paths = {}
    for path, refs in paths.items():
        diagnostics = []
        checked = check_reference(root, "res://" + refs[0].target, lambda *args, **kwargs: diagnostics.append(args))
        if checked and not diagnostics:
            local_paths[path] = refs
    ignored = ignore_rules(repository, sorted(local_paths.keys() - index))
    findings = []
    for path, refs in sorted(local_paths.items()):
        status = "index_only" if path in index else "ignored" if path in ignored else "untracked"
        findings.append({"path": path, "status": status, "ignore_rule": ignored.get(path),
                         "references": [{"source": edge.source, "line": edge.line} for edge in refs]})
    errors = [{"source": item.source, "line": item.line, "code": item.code, "hint": item.hint}
              for item in result.findings if item.severity == "error"]
    return {"schema_version": 1, "commit": commit, "project_dir": project_dir.as_posix(),
            "exit_code": 2 if errors else int(bool(findings)), "findings": findings, "errors": errors}


def add_command(commands):
    parser = commands.add_parser("compare-local", help="Find local resources absent from a Git commit")
    parser.add_argument("project", type=Path)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--format", choices=("text", "json"), default="text")


def run_cli(args):
    try:
        report = compare(Path(os.path.abspath(args.project)), args.ref)
    except (GitError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"COMPARE_ERROR  {error}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        print(f"Compared worktree resources with {report['commit']}.")
        for item in report["findings"]:
            print(f"{item['status'].upper()}  {item['path']}")
            rule = item["ignore_rule"]
            if rule is not None:
                print(f"  {rule['file']}:{rule['line']}  {rule['pattern']}")
            for edge in item["references"]:
                print(f"  {edge['source']}:{edge['line']}")
        for item in report["errors"]:
            print(f"  {item['source']}:{item['line']} {item['code']} {item['hint']}")
    return report["exit_code"]
