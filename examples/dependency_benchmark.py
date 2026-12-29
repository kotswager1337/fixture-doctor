"""Measure pure dependency traversal on a generated graph."""
import argparse
import json
import statistics
import time

from fixture_doctor.graph import Reference, dependency_chains


def measure(scenes):
    edges = [Reference(f"scenes/{index:06d}.tscn", 2, "assets/target.svg", "ext_resource")
             for index in range(scenes)]
    durations = []
    for _ in range(5):
        start = time.perf_counter()
        count = sum(1 for _ in dependency_chains(edges, "assets/target.svg"))
        durations.append(time.perf_counter() - start)
        if count != scenes:
            raise RuntimeError("The dependency count did not match the generated fixture.")
    return {"generated_scenes": scenes, "dependent_count": count,
            "samples": len(durations), "median_milliseconds": statistics.median(durations) * 1000}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenes", type=int, default=10000)
    args = parser.parse_args()
    if args.scenes < 1:
        parser.error("--scenes must be positive")
    print(json.dumps(measure(args.scenes), indent=2))


if __name__ == "__main__":
    main()
