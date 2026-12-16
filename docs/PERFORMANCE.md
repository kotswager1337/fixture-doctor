# Scan and PR benchmark

Environment: Windows, Intel Core 5 210H, Python 3.12.10. The synthetic repo has 400 text scenes, 400 resource files in the base, and 1,600 references. The head removes one texture used in four scenes. Each entry is the median of three timed runs, followed by the raw times in seconds. File generation and Git setup are outside the timed section.

| Build | Static scan in seconds | PR review in seconds |
| --- | --- | --- |
| v0.25.0 installed wheel | 1.392 (7.496, 1.392, 1.386) | 0.824 (0.910, 0.824, 0.808) |
| v0.26.0 source, caches enabled | 0.311 (1.240, 0.297, 0.311) | 0.494 (0.514, 0.491, 0.494) |
| v0.26.0 source, caches disabled | 1.311 (2.078, 1.311, 1.229) | 0.787 (0.787, 0.821, 0.784) |

The static findings and PR report classifications and impact chains had identical diagnostic fingerprints across all runs. The static fingerprint was 03b9837211c6109ea2ca13c81f47d00e86563b3230efbaf9cf20c0ad69ad8648. The review fingerprint was 48138d5f36314b0d83217d020ada513505c7c16a97cd96a67b8b072d07bb10fb.

The directory cache is scoped to one scan and indexed by directory and case-folded name. A bounded declaration cache keys on exact bytes and parser mode. A review shares immutable Git blob content by object ID across its two commits. Neither caches data across CLI runs. The analyzer code and configuration remain fixed during a run.

To rerun on an installation, use python examples/benchmark.py --files 400 --repeat 3. To compare v0.26.0 without its caches, add --without-cache.
