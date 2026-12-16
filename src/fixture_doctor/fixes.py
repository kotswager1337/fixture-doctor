import difflib
import os
import re
import stat
import sys
from collections import defaultdict
from pathlib import Path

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


def preview(root, result):
    edits = defaultdict(list)
    for item, replacement, reason in suggested_replacements(result):
        edits[item.source].append((item, replacement, reason))
    for source, suggestions in sorted(edits.items()):
        path = root / source
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or redirected(info) or any(
            redirected(parent.lstat()) for parent in path.parents
        ):
            continue
        text = path.read_bytes().decode("utf-8")
        original = re.findall(r"[^\r\n]*(?:\r\n|\r|\n|$)", text)
        if original[-1] == "":
            original.pop()
        updated = original.copy()
        changed_lines = set()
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
            yield None, f"{source}:{item.line} {reason}"
        if changed_lines:
            diff = difflib.unified_diff(original, updated, fromfile=f"a/{source}", tofile=f"b/{source}")
            yield "".join(line if line.endswith(("\r", "\n")) else line + "\n\\ No newline at end of file\n"
                          for line in diff), None


def add_command(commands):
    parser = commands.add_parser("suggest-fixes", help="Preview deterministic resource path corrections")
    parser.add_argument("project", type=Path)


def run_cli(args):
    root = Path(os.path.abspath(args.project))
    result = scan(root)
    if result.exit_code == 2:
        print("FIX_PREVIEW_ERROR  Resolve incomplete scan diagnostics first.", file=sys.stderr)
        return 2
    try:
        for diff, reason in preview(root, result):
            if diff is not None:
                sys.stdout.buffer.write(diff.encode("utf-8"))
            else:
                print(reason, file=sys.stderr)
    except (OSError, UnicodeDecodeError) as error:
        print(f"FIX_PREVIEW_ERROR  {error}", file=sys.stderr)
        return 2
    return 0
