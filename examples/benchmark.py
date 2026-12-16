import argparse
import hashlib
import json
import statistics
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

from clone_demo import git
from fixture_doctor import __version__
from fixture_doctor.review import review
from fixture_doctor.scan import scan


def create_sample(root, count):
    git(root, "init", "-b", "main")
    (root / "project.godot").write_text("config_version=5\n", encoding="utf-8")
    (root / "assets").mkdir()
    (root / "scenes").mkdir()
    for number in range(count):
        (root / f"assets/item-{number}.png").write_bytes(b"synthetic target")
        declarations = [
            f'[ext_resource type="Texture2D" path="res://assets/item-{(number + offset) % count}.png" id="{offset}"]'
            for offset in range(4)
        ]
        (root / f"scenes/item-{number}.tscn").write_text("\n".join(declarations) + "\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-m", "Record sample")
    base = git(root, "rev-parse", "HEAD")
    (root / "assets/item-0.png").unlink()
    git(root, "commit", "-am", "Remove one shared resource")
    return base, git(root, "rev-parse", "HEAD")


def evaluate(call, repeat):
    durations = []
    fingerprints = set()
    for _ in range(repeat):
        start = time.perf_counter()
        output = call()
        durations.append(time.perf_counter() - start)
        payload = json.dumps(output, sort_keys=True, ensure_ascii=True).encode("ascii")
        fingerprints.add(hashlib.sha256(payload).hexdigest())
    if len(fingerprints) != 1:
        raise RuntimeError("Diagnostics changed between repetitions.")
    return {"runs_seconds": durations, "median_seconds": statistics.median(durations),
            "diagnostic_sha256": fingerprints.pop()}


def main():
    parser = argparse.ArgumentParser(description="Benchmark a repeatable static and PR workload.")
    parser.add_argument("--files", type=int, default=400, help="Number of resources and number of scenes")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--without-cache", action="store_true")
    args = parser.parse_args()
    if args.files < 4 or args.repeat < 1:
        parser.error("Use at least four files of each kind and at least one repetition.")
    with tempfile.TemporaryDirectory(prefix="fixture-doctor-benchmark-") as directory:
        root = Path(directory).resolve()
        base, head = create_sample(root, args.files)

        options = {"use_cache": False} if args.without_cache else {}

        def check_case():
            result = scan(root, **options)
            return {"files": result.files_scanned, "references": result.references_checked,
                    "findings": [asdict(item) for item in result.findings]}

        def review_case():
            result = review(root, base, head, **options)
            return {key: result[key] for key in ("new", "existing", "resolved", "out_of_scope", "impact", "exit_code")}

        report = {"version": __version__, "resources": args.files, "scenes": args.files,
                  "references_each": 4, "check": evaluate(check_case, args.repeat),
                  "review": evaluate(review_case, args.repeat)}
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
