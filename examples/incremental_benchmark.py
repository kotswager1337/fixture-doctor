import argparse
import json
import statistics
import subprocess
import tempfile
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Compare full and incremental static analysis on one fixture.")
    parser.add_argument("--cli", default="fixture-doctor")
    parser.add_argument("--scenes", type=int, default=250)
    args = parser.parse_args()
    if args.scenes < 1:
        parser.error("Use a positive scene count.")
    with tempfile.TemporaryDirectory(prefix="fixture-doctor-incremental-") as directory:
        home = Path(directory)
        project = home / "project"
        project.mkdir()
        (project / "project.godot").write_text("config_version=5\n")
        for index in range(args.scenes):
            path = project / f"scene-{index}.tscn"
            references = [f'[ext_resource path="res://asset-{index}-{offset}.png" id="{offset}"]'
                          for offset in range(10)]
            path.write_text("\n".join(references), encoding="utf-8")

        def check(cache=None):
            options = ["--cache", str(cache)] if cache else []
            start = time.perf_counter()
            result = subprocess.run([args.cli, "check", str(project), "--format", "json", *options],
                                    capture_output=True, encoding="utf-8", check=False)
            elapsed = time.perf_counter() - start
            if result.returncode != 1:
                raise RuntimeError(result.stderr or result.stdout)
            value = json.loads(result.stdout)
            return elapsed, value, value.pop("incremental_cache", None)

        baseline = []
        incremental = []
        hits = []
        for iteration in range(3):
            cache_path = home / f"check-{iteration}.json"
            check(cache_path)
            (project / "scene-0.tscn").write_text(f'[ext_resource path="res://new-{iteration}.png"]')
            (project / f"new-{iteration}.png").write_bytes(b"fixture")
            full_time, full, _ = check()
            inc_time, cached, stats = check(cache_path)
            if full != cached:
                raise RuntimeError("Incremental diagnostics differ from the full scan.")
            baseline.append(full_time)
            incremental.append(inc_time)
            hits.append(stats["hits"])
        print(json.dumps({
            "scenes": args.scenes, "references_per_unmodified_scene": 10, "iterations": 3,
            "full_seconds": baseline, "incremental_seconds": incremental, "cache_hits": hits,
            "full_median_seconds": statistics.median(baseline),
            "incremental_median_seconds": statistics.median(incremental),
        }, indent=2))


if __name__ == "__main__":
    main()
