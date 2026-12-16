# Incremental scan measurement

Windows, Python 3.12. Same 250 scenes, with a single scene edited and one target added between runs. This records three complete CLI runs for each mode, including separate process startup and JSON output. All diagnostic reports matched after removing incremental cache counters.

Reproduce with python examples/incremental_benchmark.py --scenes 250.

```json
{
  "scenes": 250,
  "references_per_unmodified_scene": 10,
  "iterations": 3,
  "full_seconds": [
    1.2803928999928758,
    1.4540533000254072,
    1.9159067000146024
  ],
  "incremental_seconds": [
    1.2380829000030644,
    1.5145815999712795,
    1.6999711000244133
  ],
  "cache_hits": [
    249,
    249,
    249
  ],
  "full_median_seconds": 1.4540533000254072,
  "incremental_median_seconds": 1.5145815999712795
}

```
