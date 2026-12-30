import csv
import json
import os
import sys
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from itertools import islice
from pathlib import Path, PurePosixPath

from .cache import Cache


@dataclass(frozen=True)
class PropertyUse:
    node: str
    property: str
    line: int
    context: str


@dataclass(frozen=True)
class Reference:
    source: str
    line: int
    target: str
    reference_type: str
    properties: tuple[PropertyUse, ...] = ()
    resource_class: str | None = None
    declaration_end: int | None = None


def describe_edge(edge):
    origin = {
        "scene.inherited": "scene_inheritance",
        "scene.instance": "scene_instance",
        "ext_resource": "resource_declaration",
    }.get(edge.reference_type)
    if origin is None:
        origin = "script_literal" if edge.reference_type.startswith("gdscript.") else edge.reference_type
    if edge.resource_class in {"Animation", "AnimationLibrary"}:
        origin = "animation_resource" if edge.resource_class == "Animation" else "animation_library"
    data = asdict(edge)
    data["properties"] = list(data["properties"])
    if edge.reference_type.startswith("localization.remap."):
        data["locale"] = edge.reference_type.removeprefix("localization.remap.")
    return {**data, "origin": origin}


def resource_name(value):
    path = value.removeprefix("res://")
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts) or "\\" in path:
        raise ValueError("Provide a project-relative resource path without empty or dot segments.")
    if PurePosixPath(path).is_absolute() or ":" in path:
        raise ValueError("Provide a project-relative resource path.")
    return path


def dependency_chains(references, target, *, nearest_first=False):
    incoming = defaultdict(list)
    for reference in sorted(references, key=lambda edge: (edge.source, edge.line, edge.target)):
        incoming[reference.target].append(reference)
    next_edge = {target: None}
    pending = deque([target])
    while pending:
        for reference in incoming[pending.popleft()]:
            if reference.source in next_edge:
                continue
            next_edge[reference.source] = reference
            pending.append(reference.source)

    seeds = [source for source in next_edge if source != target]
    if not nearest_first:
        seeds.sort()
    for source in seeds:
        chain = []
        edge = next_edge[source]
        while edge is not None:
            chain.append(edge)
            edge = next_edge[edge.target]
        yield chain


def shortest_alternatives(references, target):
    incoming = defaultdict(list)
    for edge in sorted(references, key=lambda item: (item.source, item.line, item.target, item.reference_type)):
        incoming[edge.target].append(edge)
    distance = {target: 0}
    next_edges = defaultdict(list)
    todo = deque([target])
    while todo:
        current = todo.popleft()
        step = distance[current] + 1
        for edge in incoming[current]:
            if edge.source not in distance:
                distance[edge.source] = step
                todo.append(edge.source)
            if distance[edge.source] == step:
                next_edges[edge.source].append(edge)
    for source in sorted(next_edges):
        path = []
        stack = [iter(next_edges[source])]
        while stack:
            edge = next(stack[-1], None)
            if edge is None:
                stack.pop()
                if path:
                    path.pop()
            elif edge.target == target:
                yield [*path, edge]
            else:
                path.append(edge)
                stack.append(iter(next_edges[edge.target]))


def cycle_edges(references, target):
    incoming = defaultdict(list)
    for edge in sorted(references, key=lambda item: (item.source, item.line, item.target)):
        incoming[edge.target].append(edge)
    active = {target}
    finished = set()
    stack = [(target, iter(incoming[target]))]
    while stack:
        node, edges = stack[-1]
        edge = next(edges, None)
        if edge is None:
            active.remove(node)
            finished.add(node)
            stack.pop()
        elif edge.source in active:
            yield edge
        elif edge.source not in finished:
            active.add(edge.source)
            stack.append((edge.source, iter(incoming[edge.source])))


def compare_reports(before, after):
    if any(not isinstance(item, dict) or item.get("schema_version") != 1
           or not isinstance(item.get("chains"), list) for item in (before, after)):
        raise ValueError("Expected two dependency reports of schema 1.")
    if before.get("target") != after.get("target"):
        raise ValueError("Dependency reports must use the same target.")
    if before.get("origin_filter", []) != after.get("origin_filter", []):
        raise ValueError("Dependency reports must use the same origin filter.")
    def edges(report):
        return {(edge["source"], edge["line"], edge["target"], edge["reference_type"])
                for chain in report["chains"] for edge in chain}
    old, new = edges(before), edges(after)
    complete = all(item.get("complete") and not item.get("truncated") for item in (before, after))
    return {"schema_version": 1, "complete": complete, "observed_added": sorted(new - old),
            "removed": sorted(old - new) if complete else [], "exit_code": 0 if complete else 2}


def compare_cli(args):
    try:
        report = compare_reports(*(json.loads(path.read_text(encoding="utf-8-sig"))
                                   for path in (args.before, args.after)))
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"GRAPH_COMPARE_ERROR  {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return report["exit_code"]


def add_command(commands):
    compare = commands.add_parser("compare-dependencies", help="Compare two saved dependency reports")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path)
    parser = commands.add_parser("dependents", help="Find direct and transitive static resource dependents")
    parser.add_argument("project", type=Path)
    parser.add_argument("resource", help="Project-relative path, optionally prefixed with res://")
    parser.add_argument("--cache", type=Path, help="Reuse unchanged parsed declarations while rebuilding dependencies")
    parser.add_argument("--cache-stats", action="store_true", help="Include declaration cache metrics in JSON")
    parser.add_argument("--origin", action="append", default=[], help="Display chains containing any selected edge origin")
    parser.add_argument("--nearest-first", action="store_true", help="Show direct dependents first")
    parser.add_argument("--scene", action="append", default=[], help="Check if an explicitly named scene can reach the target")
    parser.add_argument("--group-directories", action="store_true", help="Group displayed dependent sources by directory in JSON")
    parser.add_argument("--alternatives", action="store_true", help="Include multiple shortest paths (requires --limit)")
    parser.add_argument("--cycles", action="store_true", help="Report cycle-closing edges in JSON")
    parser.add_argument("--limit", type=int, help="Maximum number of chains to display")
    parser.add_argument("--format", choices=("text", "json", "tsv"), default="text")


def run_cli(args, scan):
    try:
        target = resource_name(args.resource)
        if args.cache_stats and (args.cache is None or args.format != "json"):
            raise ValueError("--cache-stats requires --cache and JSON output.")
        scenes = sorted({resource_name(path) for path in args.scene})
        if any(not path.lower().endswith(".tscn") for path in scenes) or (scenes and args.format != "json"):
            raise ValueError("--scene requires project-relative .tscn paths and JSON output.")
        if args.group_directories and args.format != "json":
            raise ValueError("--group-directories requires JSON output.")
        if args.alternatives and args.nearest_first:
            raise ValueError("Use --nearest-first without --alternatives.")
        if args.alternatives and (args.limit is None or args.format != "json"):
            raise ValueError("--alternatives requires JSON output and --limit.")
        if args.cycles and args.format != "json":
            raise ValueError("--cycles requires JSON output.")
        if args.limit is not None and args.limit < 1:
            raise ValueError("--limit must be positive.")
        root = Path(os.path.abspath(args.project))
        cache = Cache(args.cache, root, ["dependents"]) if args.cache else None
        result = scan(root, parse_cache=cache)
        if cache is not None and result.exit_code != 2:
            cache.save()
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 2
    eligible = (shortest_alternatives(result.references, target) if args.alternatives else
                dependency_chains(result.references, target, nearest_first=args.nearest_first))
    if args.origin:
        eligible = (chain for chain in eligible
                    if any(describe_edge(edge)["origin"] in args.origin for edge in chain))
    chains = list(eligible if args.limit is None else islice(eligible, args.limit + 1))
    truncated = args.limit is not None and len(chains) > args.limit
    if truncated:
        chains.pop()
    complete = result.exit_code != 2
    if args.format == "json":
        report = {"schema_version": 1, "target": target, "complete": complete,
                  "chains": [[describe_edge(edge) for edge in chain] for chain in chains],
                  "limitations": ("Static references only. Shortest paths within the requested cap."
                                  if args.alternatives else "Static references only. One shortest chain per dependent.")}
        if args.cache_stats:
            report["cache"] = {"hits": cache.hits, "misses": cache.misses}
        if args.origin:
            report["origin_filter"] = sorted(set(args.origin))
        if args.limit is not None:
            report["truncated"] = truncated
        if scenes:
            reachable = {chain[0].source for chain in dependency_chains(result.references, target)}
            report["requested_scenes"] = {
                scene: ("reachable" if scene in reachable or scene == target else
                        "incomplete" if not complete else "no_static_path")
                for scene in scenes
            }
        if args.group_directories:
            directories = defaultdict(set)
            for chain in chains:
                source = PurePosixPath(chain[0].source)
                directories[source.parent.as_posix()].add(source.as_posix())
            report["source_directories"] = {name: sorted(sources) for name, sources in sorted(directories.items())}
        if args.cycles:
            report["cycle_edges"] = [describe_edge(edge) for edge in cycle_edges(result.references, target)]
        print(json.dumps(report, ensure_ascii=True, indent=2))
    elif args.format == "tsv":
        writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
        writer.writerow(("dependent", "source", "line", "target", "origin"))
        for chain in chains:
            for edge in chain:
                cells = [chain[0].source, edge.source, str(edge.line), edge.target, describe_edge(edge)["origin"]]
                writer.writerow(["'" + cell if cell.startswith(("=", "+", "-", "@", "\t", "\r")) else cell
                                 for cell in cells])
        if truncated:
            print("Additional chains were omitted by --limit.", file=sys.stderr)
    else:
        for chain in chains:
            print(" -> ".join([f"{edge.source}:{edge.line}" for edge in chain] + [target]))
        print(f"{len(chains)} dependent file(s). Static references only. One shortest chain per dependent.")
        if truncated:
            print("Additional chains were omitted by --limit.")
        if not complete:
            for finding in result.findings:
                if finding.severity == "error":
                    print(f"{finding.source}:{finding.line} {finding.code} {finding.hint}", file=sys.stderr)
    return 0 if complete else 2
