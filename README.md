# Fixture Doctor

For the local Windows starter, build the required artifacts first. Use the prebuilt test artifacts from a matching release when available. Run `START.cmd --check` to check the local setup.


Run the tool without arguments in an interactive terminal, or use the standalone command-line option --guide.

Fixture Doctor checks explicit Godot 4 resource paths for portability. It can also clone a public GitHub project and run a headless startup test against a specific commit. The Python package requires Python 3.12 or newer and uses the standard library. The static check runs without Godot.

It is intended for maintainers of demos, starter projects, and reproducible bug reports. The CLI has been verified locally on Windows. The CI matrix is configured for Windows and Linux.

## Quick start

See [First deployment](docs/FIRST_DEPLOYMENT.md) for a clean install, report compatibility and working negative demos.

Run these commands from the Fixture Doctor repository root in an environment with Python 3.12.

```sh
python -m pip install .
fixture-doctor --help
fixture-doctor --version
fixture-doctor check "./examples/pass"
fixture-doctor check "./examples/fail" --report "./artifacts/fixture-report.json"
```

The first demo exits with 0. The second exits with 1 and prints the following findings.

```text
CASE_MISMATCH  main.tscn:3
  Reference: res://assets/Player.svg
  Found:     res://assets/player.svg
  Hint:      Match the capitalization of each directory and file.
MISSING_RESOURCE  main.tscn:4
  Reference: res://assets/background.svg
  Hint:      No directory entry matches 'background.svg'.
MACHINE_PATH  project.godot:6
  Reference: <local-path>
  Hint:      Use a project-relative res:// path.
FAIL  2 files scanned, 4 references checked, 3 problems, 0 out of scope.
```

The JSON report includes schema version 4, tool version, scan status, exit code, counts, scope, and findings. The destination must be a new file. Missing parent directories are created on request. The report deliberately shows values from source files, which may contain local usernames or paths. Review these values before sharing a report.

Use `fixture-doctor check "./examples/pass" --format json` to print the same report schema to standard output. The CLI keeps the scan exit codes in JSON mode. If an optional report file cannot be written, the process exits with 2 and explains the write error on standard error. The JSON still contains the scan result.

## What the static check covers

| Declaration | Behavior |
| --- | --- |
| Single-line `[ext_resource ...]` header in a UTF-8 `.tscn` or `.tres` | Checks the quoted `path` attribute. If both `uid` and `path` are present, checks their agreement where sidecar evidence is available. |
| `run/main_scene` and `config/icon` in the `[application]` section of `project.godot` | Checks the quoted setting value. |
| Quoted entries under `[autoload]` in `project.godot` | Checks script and scene file paths, with or without the leading singleton marker `*`. Findings keep the original setting value. [Godot autoload documentation](https://docs.godotengine.org/en/stable/tutorials/scripting/singletons_autoload.html) |
| Explicit `res://` path | Inspects each directory entry for exact casing and reports ambiguous case-folded matches. The target must be a regular file. Traversal outside the project and through links or reparse points is reported. |
| Windows drive paths, UNC paths and Unix absolute paths | Reports machine-dependent references on either operating system. |
| Windows-incompatible path segments | Flags reserved device names, prohibited characters, and trailing dots or spaces before looking up the target. |
| `uid://` without a file path and other path formats | Lists the reference as outside the scan scope. |

Supply a directory containing `project.godot` through an unredirected path. The scan descends into subdirectories and lists skipped `.git` and `.godot` directories, links, reparse points, and non-regular scene or resource files. The line number is 1 for findings about an entry itself. The scanner accepts LF and CRLF, and ignores paths in comments, node properties and unrelated settings.

Binary resources can be targets. Their contents, script-generated paths, engine UID resolution, resource imports and Godot runtime behavior are outside the static scan's scope. A static PASS means that the scan found no problems in the supported references.

| Exit code | Meaning |
| --- | --- |
| 0 | Scan complete with no problems in scope. |
| 1 | At least one resource portability problem. |
| 2 | Invalid invocation, report write failure, or an incomplete scan. An incomplete scan retains findings from sources that could be checked. |

## Verify a fresh GitHub clone

Install Git and Git LFS with support for `git lfs ls-files --json`. For the optional smoke test, install the Godot 4 **editor**. On Windows, select the accompanying `_console.exe` if your Godot binary does not expose console output.

```sh
fixture-doctor verify-clone https://github.com/OWNER/REPO.git --ref v0.1.0
fixture-doctor verify-clone https://github.com/OWNER/REPO.git --ref main --project-dir examples/platformer --godot godot --report artifacts/clone-report.json
```

Use a branch, a tag or a full commit SHA. Use `refs/heads/NAME` or `refs/tags/NAME` to disambiguate a shared name. Omit `--ref` to verify the remote default branch. The report records the resolved commit, even when a branch or tag is supplied. The project directory defaults to the root and must stay within the clone. The optional JSON report uses schema version 4 and requires a new destination. It contains each stage's status and diagnostics, the requested ref, resolved commit, project directory, and detected Godot version when available.

**Only run this command on trusted commits and dependencies.** Both import and runtime can execute project code, including editor plugins, scripts and native extensions. In CI, use an isolated runner or container without secrets or credentials. Git fetches over HTTPS without credential helpers or prompts. Submodule remotes must be reachable over HTTPS.

1. Clone and check out the requested revision into a new temporary directory.
2. Update recursive submodules at the recorded commits and download Git LFS objects for the checkout and its submodules. Verify materialized file contents against the LFS object IDs.
3. Run the existing static resource analysis on the selected project, with file, line and reference diagnostics.
4. With `--run-godot` or `--godot PATH`, check the engine version and import headlessly, then start the default scene normally in a separate headless process with `--quit-after 60`. Check that Godot logs loading the configured scene, resolving its UID through Godot when needed. Inspect both output streams for engine and script errors, including errors Godot reports with exit code 0.
5. Clean up the temporary checkout and report the outcome. Stages after a failure are marked `SKIPPED`.

`--download-timeout` defaults to 300 seconds per Git stage. `--import-timeout` defaults to 180 seconds and `--startup-timeout` to 30 seconds. Godot version detection has a 10-second limit. All configurable timeouts use whole seconds.

| Exit code | Meaning |
| --- | --- |
| 0 | PASS for this commit and environment, including a short headless run of its startup scene. |
| 1 | Project incomplete or smoke test failed. Examples include an absent referenced texture, mismatched casing, an engine error and a startup timeout. |
| 2 | Configuration or environment error. Examples include an invalid ref or project directory, interrupted Git/submodule/LFS download, missing tools, incomplete static analysis and report write failure. |

A failed dependency transfer is reported in its Git stage as ERROR (2), before resource analysis. A missing resource found after successful downloads is FAIL (1). Gameplay, other scenes, rendering with a display, exports and longer runtime behavior require separate testing.

### Reproduce PASS and FAIL locally

The demo creates a synthetic Git repository with two commits in a temporary directory, then uses it as a local remote. Both runs use the same verification pipeline as the public command. The first commit has an ignored texture present in the author's working tree. The second commit tracks it.

```sh
python examples/clone_demo.py missing --godot godot --report artifacts/clone-missing.json
python examples/clone_demo.py tracked --godot godot --report artifacts/clone-tracked.json
```

The `missing` run exits 1 during resource analysis. The `tracked` run exits 0 after headless import and startup. When repeating the commands, choose fresh report filenames. To enable the real Godot integration test in the test suite, set `FIXTURE_DOCTOR_TEST_GODOT` to the Godot executable path.

### Verify before release

The [manual GitHub Actions workflow](.github/workflows/verify-release.yml) takes a trusted public demo repository, its reviewed full commit SHA and an optional project subdirectory. It runs the verifier in a container on an ephemeral runner without passing secrets and uploads the generated report even when verification fails.

## Review a Godot pull request

```sh
fixture-doctor review-pr . --base BASE_SHA --head HEAD_SHA
fixture-doctor review-pr ./examples/platformer --base BASE_SHA --head HEAD_SHA --report artifacts/pr-review.json
```

Git resolves both refs to full commit IDs. Fixture Doctor reads committed paths and source blobs for the selected project, including scenes the PR did not touch. Local edits, staged files and untracked files have no effect. The review uses the same static rules as `check` and reads exact path spelling on Windows and Linux. Submodule contents, Git LFS downloads and Godot execution are outside this review. Use `verify-clone` for the separate import and startup probe on trusted commits.

- **NEW** means a problem exists in the checked commit with no matching occurrence in the base.
- **EXISTING** means both versions contain an occurrence with the same diagnostic code, source path and resource reference. Moving a diagnostic down the file preserves its match, and each occurrence is paired only once.
- **RESOLVED** means a base occurrence has no match in the checked commit.

The review uses Git rename detection within the selected project. It accepts a uniquely matched identical source and can also accept a Git-detected edited rename when one removed and one added source remain. When source moves cannot be uniquely established, the report lists the affected paths and matches the remaining findings by path.

JSON schema version 4 records both commit IDs, scope, counts, all three groups, out-of-scope findings, rename mappings and limitations. Use a new report filename on each run. Exit **0** means the comparison completed with no new problems, **1** means it completed with new problems, and **2** means it was incomplete or there was a configuration or reporting error. After an incomplete scan the JSON retains available observations and comparison groups are provisional. When one commit is unavailable it retains the other commit's observations without classifying them.

### Try the merge review locally

```sh
python examples/review_demo.py fail --report artifacts/pr-review-fail.json
python examples/review_demo.py pass --report artifacts/pr-review-pass.json
```

The demo generates a temporary Git repository with a project in `examples/platformer`. The first run compares a base commit to a test merge and returns 1 (one NEW and one EXISTING). The second restores the texture and returns 0 (zero NEW and one EXISTING).

### Require the review on GitHub

Copy the [PR workflow](.github/workflows/review-pr.yml) to the Godot repository. In **Settings → Secrets and variables → Actions → Variables**, set `FIXTURE_DOCTOR_REPOSITORY` to the trusted tool's `OWNER/REPOSITORY` and `FIXTURE_DOCTOR_COMMIT` to a reviewed full commit SHA containing `review-pr`. Optionally set `GODOT_PROJECT_DIR` to the repository-relative Godot directory. The workflow installs Fixture Doctor from the pinned tool revision, with read-only permissions. It compares the event's base SHA to GitHub's test merge SHA and uploads the JSON report after a failed review as well as a passing one. [GitHub pull request event and merge SHA](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)

Run the workflow once so that GitHub knows the check name. In the target branch's ruleset or protection rule, enable **Require status checks to pass** and select **Godot resource regressions** from GitHub Actions. Require the branch to be up to date if the base can move between checks. Require maintainer review for workflow changes, for example with CODEOWNERS and required code-owner reviews. A repository that uses a merge queue needs a separate `merge_group` integration. [GitHub required status checks](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks)

## Annotate a static check on pull requests

Place this workflow in `.github/workflows/check-demo.yml` in a checkout that contains Fixture Doctor and the demo. Adjust the package and demo paths to match your checkout.

```yaml
name: Demo portability
on: pull_request
jobs:
  demo:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: python -m pip install .
      - run: fixture-doctor check "./examples/pass" --format github
```

The `github` format uses paths relative to `GITHUB_WORKSPACE`, or the working directory when run locally. Findings outside that directory still appear in the job log without an inline file location. Portability and scan problems are errors, and skipped items are notices. Exit codes stay the same. Annotations contain diagnostic hints, which may include filenames. [GitHub workflow commands](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands)

See the [contribution guide](CONTRIBUTING.md), [bug report form](.github/ISSUE_TEMPLATE/bug_report.yml), [security policy](SECURITY.md), [change history](CHANGELOG.md), and [license](LICENSE). See the [release notes and publication guide](docs/RELEASING.md) for the local release history.

### v0.8.0

`--summary-only` prints totals without exposing individual paths.

### v0.9.0

`--group-by-code` adds finding counts by diagnostic code to JSON.

### v0.10.0

`--fail-on-scope` makes otherwise passing projects with skipped references exit 1.

### v0.11.0

`--annotations-limit N` bounds GitHub annotations and reports omissions without changing scan results.

### v0.13.0

`--markdown-summary summary.md` creates a Markdown report at a new path. It can be copied to a GitHub job summary.

## Windows starter

Open START.cmd from this folder. See [local verification](RELEASE_NOTES.md) for what was exercised.

## Report schema 2

Check, clone and PR reports retain existing fields and add a nullable `reference_type` to scan findings. Accept schema 2 to read this field. `PARSE_ERROR` identifies an unchecked declaration and preserves the incomplete exit code 2.

## UID sidecar evidence (schema 3)

For paired UID and path declarations, `uid_checks` records match, conflict or insufficient_data with the contributing sidecar paths. Check includes the list at the top level, verify-clone in the resources stage, and review-pr in each commit scan. Schema 2 finding fields remain available. A conflict makes the scan fail. A UID-only declaration remains outside path analysis.

Only adjacent, regular .uid and resource files count as evidence. Commit reviews use that commit's files. The engine's import metadata and .godot cache are outside this check. When a UID is known for a renamed resource, review can report both the missing old path and the UID conflict.

## Static GDScript calls

The scanner checks single-argument bare load and preload calls with a single-quoted or double-quoted literal in .gd files. It ignores comments, ordinary strings and method calls. Dynamic arguments are listed as DYNAMIC_REFERENCE. Symbol shadowing, runtime execution and arbitrary GDScript expressions are outside this lexical check.

## Static dependency graph

Run `fixture-doctor dependents ./examples/pass res://assets/player.svg`. The report shows a shortest chain per direct or transitive dependent, including the line of each reference. It follows declarations in the static scanner's scope, including references to missing targets. Cycles are visited once. Dynamic loading, UID aliases and noncanonical paths are outside the graph. Use `--format json` for structured chains.

## Pull request impact (review schema 4)

The `impact` list names paths that resolved in the base and are now missing or capitalized differently. Each includes the head's direct reference lines and transitive scene chains, including unchanged scenes. A deleted path may be the result of a rename. The report establishes the break at the old path. The earlier review keys and NEW, EXISTING and RESOLVED classifications are retained. The check and clone schemas remain at 3.

## Adopt checks with a baseline

Run `fixture-doctor baseline ./game baseline.json` once. Commit and review the generated file. Use `fixture-doctor check ./game --baseline baseline.json` to show existing problems while failing on new ones. Incomplete scans still exit 2. Matches ignore line numbers and preserve counts of repeated problems. To refresh, create a new baseline file and review its difference before replacing the old file. The check report schema 4 adds an optional baseline section with a classification for each problem index.

## Scan a repository of Godot projects

Run `fixture-doctor check-all . --format json` to discover exact project.godot filenames and get one report per project. To select a subset, pass `--config fixture-doctor.toml` with `projects = ["game", "examples/demo", "addons/sample"]`. Paths are relative to the scanned repository directory. Nested projects have separate res:// namespaces. Exit status is the highest per-project scan code.

Clone verification now defaults to static mode. For trusted code, use `--run-godot` to select the editor on PATH, or retain an explicit `--godot PATH`. Clone schema 4 adds mode, an engine compatibility stage, executed flags and failed_stage on failures.

## Diagnose worktree-only resources

Run `fixture-doctor compare-local ./game --ref HEAD`. A regular resource can exist in the working project but fail after a clone if it is absent from the selected commit. The report distinguishes IGNORED, UNTRACKED and INDEX_ONLY paths and shows the matching Git ignore rule when available. Run `--format json` for line references and the exact commit ID.

To reproduce the ignored texture case, run `python examples/compare_local_demo.py` with Fixture Doctor installed. The demo builds a temporary Git repository and exits 1 on the intended finding.

## Static export configuration check

Run `fixture-doctor check-export ./game --preset Linux --format json`. This checks `all_resources` presets and comma-separated `exclude_filter` values containing literal paths or simple `*` wildcards. The paths are relative to the project, optionally prefixed by `res://`. If a known rule matches a resource in a scene's static dependency chain, the result reports a potential conflict. Unsupported preset modes and patterns are identified separately.

The report always marks export_executed as false. To verify an actual export, run Godot with the intended preset and its matching templates and inspect the resulting package. See [Godot's export documentation](https://docs.godotengine.org/en/stable/tutorials/export/exporting_projects.html).

For a copyable, public-repository PR setup and branch protection steps, see [Install the PR check](docs/GITHUB_ACTIONS.md).
- [Repeatable performance benchmark](docs/PERFORMANCE.md)

## Preview path fixes

Run `fixture-doctor suggest-fixes ./game`. The diff appears on standard output and the justification on standard error. The preview can correct uniquely verified file casing or an old missing path when one regular sidecar-backed resource has the declared UID. Ambiguous case collisions, uncertain source locations, and multiple UID candidates produce no edit. Review the diff before applying it with Git or an editor. The command never writes source files.

See [Public Godot regression corpus](docs/PUBLIC_CORPUS.md) for a reproducible static scan.

## Confidence in findings

Finding records now include the additive certainty field. Confirmed findings have static evidence. Unverified findings name the limitation or scan error, such as a dynamic resource path or a Git submodule selected through an unavailable Git pointer. Potential export exclusions report suspected. The existing severity and exit codes retain their meanings.

Finding JSON includes a stable finding_id. Its input is the finding code, source path, reference and declaration type. It ignores line number. Repeated indistinguishable findings share an identifier but keep distinct locations and multiplicity. Baseline files still use their original schema and comparison identity.

## Configure check rules

Pass --rules rules.toml to check. A [rules] table maps codes to error, warning or off. Each [[exceptions]] item supplies rule, path (case-sensitive project-relative glob) and reason. A matching exception sets the effective level to off. Original findings remain in JSON alongside rule_decisions. Parser and I/O errors remain blocking. Use fixture-doctor explain MISSING_RESOURCE scenes/demo.tscn --rules rules.toml to see the applied rule and exceptions.

## Validate Godot versions

With the wheel installed, run python examples/engine_matrix.py --godot <editor> repeatedly for multiple editors in the same command. Each editor runs the same trusted fixture through clone, static verification, engine identification, import and startup. The report lists each binary version and stage. Missing editors are marked SKIPPED and cause an incomplete return code. This matrix records compatibility for tested binaries and fixtures.

PackedScene dependencies associated with a literal node instance are labeled scene.inherited for an inherited root and scene.instance for ordinary instances. The graph traces through the declared scene to its own dependencies.

External .gdshader and .gdshaderinc files support quoted #include paths, including paths relative to their containing file. Comments are ignored and graph traversal handles cycles. Conditional preprocessing and built-in shaders are outside this static analysis. See [shader preprocessing](https://docs.godotengine.org/en/stable/tutorials/shaders/shader_reference/shader_preprocessor.html).

The scanner checks file-relative external buffer and image URIs in .gltf files. Data URIs and buffer-view images need no external file; remote URIs are outside static verification. JSON dependency diagnostics point to the model document. Malformed JSON includes its parser line. See the [glTF specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html).

The scanner checks the script setting in addons/**/plugin.cfg. The editor_plugins enabled list in project.godot marks active add-ons. A missing inactive or unknown add-on script is shown without blocking an ordinary scan. Autoloads are checked independently.

Static GDScript checking also supports FileAccess.get_file_as_string, FileAccess.get_file_as_bytes and FileAccess.open with the explicit READ mode. Literal res:// inputs enter the dependency and export graphs. Nonliteral inputs remain outside the scope. See [Godot FileAccess](https://docs.godotengine.org/en/stable/classes/class_fileaccess.html).

## Export a trusted project

Use fixture-doctor build-export ./examples/export_demo --preset Desktop --godot <editor> --output godot-pack.zip --trusted. This uses a fresh temporary copy, imports resources and exports a Godot pack. Use --mode debug --entry game.exe for a complete desktop debug export or --entry index.html for the Web preset. Debug export writes a new bundle directory. The trusted editor's matching templates are needed for executable exports. JSON distinguishes project/preset errors, missing templates, engine failures and timeouts. See the [Godot command-line documentation](https://docs.godotengine.org/en/stable/tutorials/editor/command_line_tutorial.html).

Run fixture-doctor inspect-pack godot-pack.zip to list members, sizes and SHA-256 digests without extracting the ZIP. A mapping is confirmed only when a Godot sidecar names a target in that same ZIP. Unknown remaps are included for inspection. PCK and executable bundles are outside this ZIP inspector.

Use fixture-doctor test-desktop ./bundle/game.exe --bundle ./bundle --trusted --ready FIXTURE_DOCTOR_READY --argument=--headless. The trusted bundle is copied before execution, and the test stops on an exact readiness line, early exit, crash or timeout. Remove --argument=--headless to test the normal display startup.

Install the optional web dependencies (pip install 'fixture-doctor[web]') and install Playwright Chromium or select an existing Chromium executable with --chromium. Use fixture-doctor test-web ./web --ready fixtureDoctorReady --trusted. The trusted build is served with isolation headers on loopback. Missing local boot files and page errors are reported. The exported game should set globalThis.fixtureDoctorReady to true at the moment it can be used.

Run fixture-doctor compare-packs before.zip after.zip --fail-on-removal --max-growth-bytes 5000000 to compare archive-member paths, byte digests and uncompressed content size. The trusted export demo's Broken preset omits runtime.json while the source-tree copy still contains it.

Run fixture-doctor ci-profile pr ./game --base BASE --head MERGE for a Git-only review. The release profile requires --trusted and explicitly selected clone, pack export or desktop stages; the JSON report records each stage and preserves the exact commit from review/clone. After a failed stage, subsequent selected stages are skipped.

Use fixture-doctor sarif check.json --output results.sarif to convert a check or PR report. SARIF contains repository-relative source URIs, line locations and stable finding fingerprints. For check results, configured warnings become SARIF warnings and disabled findings use the SARIF none level. To import on supported repositories, follow [GitHub's upload instructions](https://docs.github.com/en/code-security/how-tos/find-and-fix-code-vulnerabilities/integrate-with-existing-tools/upload-sarif-file). Keep the read-only PR workflow separate from any trusted upload workflow that needs security-events permission.

Run fixture-doctor matrix-report expected.json to summarize explicit CI matrix jobs. The manifest is a JSON array with id, platform, godot and report fields. Report paths are relative to the manifest. Missing or invalid jobs are incomplete and return 2. Individual report paths and status counts appear in JSON. Add --format text for a terminal summary.

Run fixture-doctor verify-artifact game.zip artifact.json --version 1.0.0. The JSON metadata supplies sha256, version and optionally commit. The verifier compares the exact artifact hash and any supported embedded version (wheel metadata or a ZIP fixture-release.json). A matching commit claim is metadata only. It does not prove which commit produced the bytes.

In a separate Godot repo, run fixture-doctor init-ci . --project game --tool-commit FULL_SHA. The tool shows a proposed workflow patch and TOML configuration. It only creates a new fixture-doctor.toml when --write-config is supplied. Inspect the patch and follow docs/GITHUB_ACTIONS.md. To reproduce locally, use fixture-doctor ci-profile pr ./game --base BASE --head MERGE before installing the required check.

Run fixture-doctor html-report review.json --output review.html, then open the file offline. Use the same command with matrix-report JSON to browse CI jobs grouped by status. The PR page shows finding groups and affected scene paths with local text and section filters. Both filters can be used together. Repo-provided text is escaped and the page loads no assets from the network.

Save a preview with fixture-doctor suggest-fixes ./game --save-plan approved.json. Review the diff, then run fixture-doctor apply-fix ./game approved.json --source scene.tscn --apply. The tool recomputes the fix and checks the original and suggested hashes before changing the selected file. Re-scan results determine the exit code after a write. Any changed source or changed target requires a new preview.

Run fixture-doctor check ./game --cache local-cache.json to reuse parsed declarations for unchanged contents, parser mode and project-relative context. The analyzer version and rule/baseline content are part of the cache header. Dependency targets and current path spelling are rechecked every time. Use a local trusted cache path. JSON reports add hit/miss counts. See examples/incremental_benchmark.py for the equivalence and timing test.
- [Incremental scan timings and methodology](docs/INCREMENTAL.md)

Split check-all ./repo --format json across --shard 1/2 and --shard 2/2 on the same commit and config. Merge the resulting JSON files with fixture-doctor merge-shards one.json two.json. The combined report matches the ordinary JSON check-all result. Missing, invalid and repeated reports return 2.

See [Pilot and public interfaces](docs/PILOT.md) for a clean install, report compatibility and the three acceptance demos.

Run fixture-doctor inspect-imports ./game to check source paths in existing
Godot .import sidecars. Keep generated .godot/imported files out of version
control. This static check leaves importer-specific decoding and rebuilds to
the Godot editor.

Run fixture-doctor check-policy ./game --policy policy.toml to validate local
project requirements. Use [project] with require_main_scene = true and, for
example, required_resources = ["res://assets/icon.svg"]. The main scene rule
requires an explicit res:// path. A UID-only declaration provides insufficient
path evidence for this policy.
