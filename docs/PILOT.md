# Pilot and public interfaces

## Install

Create a fresh Python 3.12 virtual environment, then install the wheel via python -m pip install --no-deps <wheel>. Run fixture-doctor --version and fixture-doctor check ./examples/pass --format github from extracted sources. Git is required for PR and clone tests, Git LFS for clone tests, and Godot 4 with the matching template for a runnable export. The optional web extra also needs Chromium.

## Three reproducible demos

Run these commands from extracted v0.53.0 sources with the wheel installed:

```text
python examples/pilot_demo.py pr --reports evidence-pr
python examples/pilot_demo.py export --godot PATH_TO_GODOT_EDITOR --reports evidence-export
python examples/pilot_demo.py onboarding --reports evidence-onboarding
```

- PR: a test merge removes a resource used by the unchanged hospital scene. The report retains the base and test merge IDs and the impact chain. A repaired commit passes.
- Export: run the game directly in Godot, then create a good Windows Desktop export and one whose preset excludes runtime.json. The good export prints the readiness line. The broken export exits before it can become ready. Use the matching Windows Desktop debug template.
- Onboarding: initialize an independent synthetic repository locally, generate its config and workflow diff, check that Git can apply the diff and run the first PR control against two known commits.

The demos use synthetic projects and run locally. Use an opt-in pilot only after agreement with an independent maintainer.

## Commands and report compatibility

| Commands | Public contract |
| --- | --- |
| check, review-pr, verify-clone | JSON schema 4 for each command; later additive fields include certainty and finding_id. |
| baseline, explain, check-all, dependents, compare-local | Explicit baseline/config and static data-only scans. Baseline JSON keeps schema 1. |
| check-export, build-export, inspect-pack, compare-packs | Static preset hints, trusted export and ZIP file/hash comparisons. |
| test-desktop, test-web | Trusted startup probes with explicit readiness. |
| ci-profile, matrix-report, merge-shards | Stage, job and shard results; incomplete aggregation returns 2. |
| sarif, html-report | Offline conversion of saved static reports. SARIF emits revision 2.1.0; HTML escapes repository data. |
| verify-artifact, init-ci, suggest-fixes, apply-fix | Verify bytes and metadata, preview workflow/config and deterministically apply one approved source edit. |

Use fixture-doctor COMMAND --help for exact options. Commands generally return 0 for completion, 1 for a finding/failure, and 2 for invalid or incomplete analysis. Commands that build or run trusted code mark the completed stages. Preview commands can succeed when a report contains a negative finding. Compare report schema_version per command and tolerate extra fields. Existing configuration and baseline formats remain readable; optional features require explicit arguments. 

### Compatibility with earlier releases

Version 0.60.0 replays JSON captured from the published 0.55.0 and 0.58.0 wheels.
Existing rules TOML and schema 1 baselines from 0.58.0 can be passed directly to
check. Historical schema 4 check reports can be rendered with html-report or
converted with sarif. Preserve the report's optional rule_decisions field when
converting to SARIF so warnings and exceptions retain their levels.

PR reports retain schema 4. The additive diagnostics array identifies phases
that failed and names the affected side when known. coverage summarizes each
side as complete, partial or unavailable. Counts of excluded references and
confirmed problems are separate. A complete scan can contain out-of-scope
references. When the overall analysis is incomplete, inspect both sides'
observed_problems and treat new/resolved classifications as provisional.

PR comparison reads the original spelling of committed paths. The local
directory name can be normalized to resolve a Windows alias without changing
the spelling compared inside the selected Git trees. Quote project paths with
spaces in shell invocations and carry JSON strings as UTF-8.

For regression comparisons, pin the tool version, rules, baseline and source
commit. Compare static findings in emitted order, including source, line,
reference and code. Execution reports may include machine-specific properties
and should be retained separately from static diagnostic comparisons.

Dependency edges can include direct ExtResource property assignments with
node, property and line. Explicit assignments on inherited nodes in child
scenes are marked override. The base dependency remains in static impact:
the base scene can still need that resource to load. Dynamic assignments,
arrays, dictionaries and implicit inherited properties are outside this
property attribution.

Animation dependencies cover explicit AnimationLibrary and Animation external
resources in text scenes and resources. NodePath tracks identify nodes and
properties rather than project files. Evaluating those paths, binary animation
formats and dynamically built or loaded animations requires separate checks.

Run python examples/agent_repair_demo.py after installing the wheel. The demo
renames a texture, reads the check JSON, previews a source patch, checks the
patch in a disposable copy and explicitly approves it in the demo project.
A coding agent can reproduce these steps through the same CLI. Inspect
verified.resolved and after.findings for the outcome.

The export demo now retains export-Desktop.json and export-Broken.json as
well as the startup reports. Godot can run the source copy because runtime.json
is present. The Broken preset excludes it from the exported game. Compare the
build reports with the startup reports to distinguish successful packaging
from a game that can actually read its runtime data.

## End-to-end release demo

From extracted sources, install the matching wheel and run the complete
local flow with the matching Windows Desktop debug export template.

```text
python examples/full_release_demo.py --cli PATH_TO_FIXTURE_DOCTOR --godot PATH_TO_GODOT_EDITOR --reports evidence-release
```

The same disposable project supplies the original PR findings, dependency
chain, patch preview, isolated fix verification, clean rescan and two Windows
export outcomes. Exit 0 means the invoked check passed. Exit 1 denotes a
confirmed finding or test failure. Exit 2 denotes invalid inputs or an
incomplete run. Use the per-command schema and exit code for automation.

## Automation reference

| Command | Example invocation and output |
| --- | --- |
| check-policy | check-policy ./game --policy policy.toml emits requirement findings. |
| inspect-imports | inspect-imports ./game checks source paths declared in .import files. |
| check-pack | check-pack game.zip --contract release.toml --platform windows checks ZIP format, required members and uncompressed bytes. |
| compare-packs | compare-packs before.zip after.zip --details adds per-file sizes and digests for changed entries. |
| report-schema | report-schema check or report-schema review-pr emits the corresponding JSON Schema for reports. |
| explain | explain --report report.json --finding-id ID reads the finding and saved rule decision. |
| suggest-fixes | suggest-fixes ./game --format json --code CASE_MISMATCH --save-plan approved.json previews matching edits. |
| verify-fix | verify-fix ./game approved.json --source scene.tscn checks a disposable copy. |
| report-history | report-history v1=first.json v2=second.json compares matched static report types in release order. |

A check-pack policy uses a TOML table such as [platform.windows], with
format = "zip", required = ["game.exe"] and max_uncompressed_bytes = 100000000.
Use the command help for further arguments and keep report or policy files
outside the game folder when they are not intended to ship with the game.

verify-fix returns 1 for a newly introduced problem, 2 for an incomplete run
and 0 when no new problems were added. Inspect after_exit_code and remaining
to see whether previously existing findings are still present.

Run fixture-doctor dependents ./examples/dependency_demo missing.svg --format json.
The three affected sources include base.tscn directly and both a.tscn and b.tscn
through the base scene. The sample intentionally omits the target asset.

For a Web export, build the trusted Web preset from examples/export_demo,
then run fixture-doctor test-web with --ready fixtureDoctorReady and --trusted.
Use the Godot editor and matching Web templates for the export. In a disposable
copy of the output, remove the generated WASM and rerun. The report identifies
the failed request and groups repeated attempts to fetch the same file.

Consumers should preserve and ignore fields they do not recognize in schemas
that retain a version. Required invariants are captured by report-schema.
Dependency reports are schema 1 and static check and review reports are schema 4.
Compare an identical command and target across runs. A truncated report provides
observations about shown findings without evidence that omitted findings resolved.

Static PR review reads Git objects and does not execute the game. A checkout
can include submodule references, linked paths and Git LFS pointers whose
contents are outside this review. Read scope, diagnostics and the per-side
coverage summary before treating a report as exhaustive. Run startup, import
and export checks only against explicitly trusted projects.

## Compatibility checkpoint v0.154.0

Use the full release demo to validate the complete review, affected-scene
discovery, preview, isolated recheck and paired Windows exports. Use
compare-dependencies with reports on the same target and a complete,
untruncated baseline. When examining readiness, keep artifact hashes and
selected Godot version alongside the startup report.
