import difflib
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from .build_export import copy_project
from .graph import dependency_chains
from .scan import redirected, scan


def suggested_replacements(result):
    uid_matches = defaultdict(set)
    for check in result.uid_checks:
        if check["status"] == "conflict":
            uid_matches[check["source"], check["line"], check["path"]].update(check["uid_paths"])
    for item in result.findings:
        if item.code == "CASE_MISMATCH" and item.found:
            yield item, item.found, "Exact spelling verified in the project."
        elif item.code == "MISSING_RESOURCE":
            choices = uid_matches[item.source, item.line, item.reference]
            if len(choices) == 1:
                yield item, next(iter(choices)), "One regular resource has the declared UID sidecar."


def proposals(root, result, codes=()):
    edits = defaultdict(list)
    for item, replacement, reason in suggested_replacements(result):
        if not codes or item.code in codes:
            edits[item.source].append((item, replacement, reason))
    for source, suggestions in sorted(edits.items()):
        path = root / source
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or redirected(info) or any(
            redirected(parent.lstat()) for parent in path.parents
        ):
            continue
        before = path.read_bytes()
        text = before.decode("utf-8")
        original = re.findall(r"[^\r\n]*(?:\r\n|\r|\n|$)", text)
        if original[-1] == "":
            original.pop()
        updated = original.copy()
        changed_lines = set()
        messages = []
        for item, replacement, reason in suggestions:
            index = item.line - 1
            if index >= len(original) or index in changed_lines:
                continue
            # Reuse a single exact quoted token on the reported line.
            raw = item.reference
            tokens = [quote + raw + quote for quote in ('"', "'")]
            found = [token for token in tokens if token in original[index]]
            if len(found) != 1 or original[index].count(found[0]) != 1:
                continue
            token = found[0]
            quote = token[0]
            if quote in replacement or "\\" in replacement or any(ch in replacement for ch in "\r\n"):
                continue
            marker = "*" if raw.startswith("*") else ""
            updated[index] = original[index].replace(token, quote + marker + replacement + quote, 1)
            changed_lines.add(index)
            messages.append(f"{source}:{item.line} {reason}")
        if changed_lines:
            diff = difflib.unified_diff(original, updated, fromfile=f"a/{source}", tofile=f"b/{source}")
            rendered = "".join(line if line.endswith(("\r", "\n")) else line + "\n\\ No newline at end of file\n"
                               for line in diff)
            yield source, before, "".join(updated).encode("utf-8"), rendered, messages


def add_command(commands):
    parser = commands.add_parser("suggest-fixes", help="Preview deterministic resource path corrections")
    parser.add_argument("project", type=Path)
    parser.add_argument("--code", action="append", default=[], help="Preview only this finding code (repeatable)")
    parser.add_argument("--source", help="Preview only this exact source path")
    parser.add_argument("--format", choices=("diff", "json"), default="diff")
    parser.add_argument("--save-plan", type=Path, help="Record proposed hashes for approval")
    verify = commands.add_parser("verify-fix", help="Rescan an approved correction in a disposable copy")
    verify.add_argument("project", type=Path)
    verify.add_argument("plan", type=Path)
    verify.add_argument("--source", required=True)
    apply = commands.add_parser("apply-fix", help="Apply a previously approved deterministic correction")
    apply.add_argument("project", type=Path)
    apply.add_argument("plan", type=Path)
    apply.add_argument("--source", required=True, help="One exact project-relative source from the plan")
    apply.add_argument("--apply", action="store_true", required=True)


def run_cli(args):
    root = Path(os.path.abspath(args.project))
    result = scan(root)
    if result.exit_code == 2:
        print("FIX_PREVIEW_ERROR  Resolve incomplete scan diagnostics first.", file=sys.stderr)
        return 2
    try:
        records = [item for item in proposals(root, result, args.code)
                   if args.source is None or item[0] == args.source]
        if args.save_plan is not None:
            data = {"schema_version": 1, "files": [
                {"source": source, "before": hashlib.sha256(before).hexdigest(),
                 "after": hashlib.sha256(after).hexdigest()}
                for source, before, after, _, _ in records
            ]}
            if args.code:
                data["codes"] = sorted(set(args.code))
            with args.save_plan.open("x", encoding="utf-8") as file:
                json.dump(data, file, indent=2)
                file.write("\n")
        if args.format == "json":
            drafts = []
            for source, _, _, diff, messages in records:
                scenes = sorted({chain[0].source for chain in dependency_chains(result.references, source)
                                 if chain[0].source.lower().endswith(".tscn")})
                drafts.append({"source": source, "diff": diff, "messages": messages, "dependent_scenes": scenes})
            options = []
            for check in result.uid_checks:
                if (check["status"] == "conflict" and len(check["uid_paths"]) > 1
                        and (args.source is None or check["source"] == args.source)
                        and (not args.code or "MISSING_RESOURCE" in args.code)):
                    options.append({"source": check["source"], "line": check["line"],
                                    "reference": check["path"], "candidates": check["uid_paths"]})
            print(json.dumps({"schema_version": 1, "proposals": drafts, "ambiguous": options},
                             ensure_ascii=True, indent=2))
            return 0
        for _, _, _, diff, messages in records:
            sys.stdout.buffer.write(diff.encode("utf-8"))
            for message in messages:
                print(message, file=sys.stderr)
    except (OSError, UnicodeDecodeError) as error:
        print(f"FIX_PREVIEW_ERROR  {error}", file=sys.stderr)
        return 2
    return 0


def verified_proposal(root, plan_path, source):
    data = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    if data.get("schema_version") != 1 or not isinstance(data.get("files"), list):
        raise ValueError("Unsupported approval plan.")
    choices = [item for item in data["files"] if item.get("source") == source]
    if len(choices) != 1:
        raise ValueError("Select exactly one source file recorded in the plan.")
    plan = choices[0]
    initial = scan(root)
    if initial.exit_code == 2:
        raise ValueError("Resolve incomplete scan diagnostics first.")
    codes = data.get("codes", [])
    if not isinstance(codes, list) or not all(isinstance(code, str) for code in codes):
        raise ValueError("Invalid finding codes in approval plan.")
    selected = next((record for record in proposals(root, initial, codes) if record[0] == source), None)
    if selected is None:
        raise ValueError("The approved correction cannot be verified in the current project.")
    source, before, after, _, _ = selected
    if plan.get("before") != hashlib.sha256(before).hexdigest() or plan.get("after") != hashlib.sha256(after).hexdigest():
        raise ValueError("Project bytes or proposed correction changed. Generate a fresh preview.")
    return initial, before, after


def verify_cli(args):
    try:
        root = Path(os.path.abspath(args.project))
        with tempfile.TemporaryDirectory(prefix="fixture-doctor-fix-") as directory:
            copy = Path(directory) / "project"
            copy_project(root, copy)
            initial, _, updated = verified_proposal(copy, args.plan, args.source)
            (copy / args.source).write_bytes(updated)
            final = scan(copy)
        before = Counter(item.finding_id for item in initial.findings if item.severity == "problem")
        after = Counter(item.finding_id for item in final.findings if item.severity == "problem")
        added = after - before
        removed = before - after

        def describe(findings, changes):
            remaining = changes.copy()
            records = []
            for item in findings:
                if item.severity == "problem" and remaining[item.finding_id]:
                    remaining[item.finding_id] -= 1
                    records.append(asdict(item))
            return records

        code = 2 if final.exit_code == 2 else int(bool(added))
        result = {"schema_version": 1, "before_exit_code": initial.exit_code, "after_exit_code": final.exit_code,
                  "resolved": sorted(removed.elements()), "new": sorted(added.elements()),
                  "resolved_findings": describe(initial.findings, removed), "new_findings": describe(final.findings, added),
                  "remaining": sorted((before & after).elements()), "exit_code": code}
        print(json.dumps(result, indent=2))
        return code
    except (OSError, ValueError, TypeError, AttributeError) as error:
        print(f"FIX_VERIFY_ERROR  {error}", file=sys.stderr)
        return 2


def apply_cli(args):
    root = Path(os.path.abspath(args.project))
    temporary = None
    try:
        source = args.source
        _, before, after = verified_proposal(root, args.plan, source)
        path = root / source
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(after)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
        info = path.lstat()
        if redirected(info) or not stat.S_ISREG(info.st_mode) or path.read_bytes() != before:
            raise ValueError("Source changed before write.")
        os.replace(temporary, path)
        temporary = None
        result = scan(root)
        print(f"Applied verified correction to {source}. Rescan exit code: {result.exit_code}.")
        return result.exit_code
    except (OSError, ValueError, TypeError, AttributeError) as error:
        print(f"FIX_APPLY_ERROR  {error}", file=sys.stderr)
        return 2
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
