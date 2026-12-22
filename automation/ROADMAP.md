# Fixture Doctor - 30-Update Roadmap

This roadmap is the planning source for `automation/controller.py`. The machine-readable source
is `automation/roadmap.json`; progress is tracked separately in `automation/update-progress.json`.
Every update is a proposal until implemented, verified and (when permitted) merged. Reevaluate the
remaining roadmap after each integrated update and record obsolete items rather than silently deleting them.

- Base version: `0.58.0`
- Target version: `0.88.0`
- Updates: 30
- Baseline verification: Public repository kotswager1337/fixture-doctor: latest release/tag v0.58.0, source __version__ 0.58.0, main c25ce41a1bc13ba21f75cc37c5ba33701802e04a (verified 2026-12-21).
- Every update changes one coherent behaviour, adds tests, and keeps existing documented report schemas and exit codes compatible unless explicitly documented.

## Priority definitions

- **P0**: Blocks correct/structured operation, data safety or an existing user workflow.
- **P1**: High reliability, security, testing or compatibility value.
- **P2**: Valuable improvement or feature, safe to defer if priorities change.

## Standard controls for every update

- **Dependencies:** Python 3.12+ standard library, existing unittest suite, and GitHub Actions CI. New build/test dependencies must be pinned and optional at runtime.
- **Risk assessment:** changes stay focused on the named files; platform, path, encoding and report-compatibility risks are covered by regression tests.
- **Rollback:** revert the focused commit or close the pull request without merging. No schema 1 field is removed without a documented migration.
- **Release gate:** local verification must pass, GitHub required checks must pass, and no publication blocker (license, repository policy or secret scan) may be bypassed.

## Summary by category

| Category | Focus | Updates | Range |
| --- | --- | --- | --- |
| A | Critical bug fixes and reliability | 6 | 0.59.0 - 0.78.0 |
| C | Performance optimization | 3 | 0.71.0 - 0.73.0 |
| D | Security improvements | 3 | 0.64.0 - 0.66.0 |
| E | CLI and user experience | 4 | 0.67.0 - 0.70.0 |
| F | New Godot analysis functionality | 4 | 0.74.0 - 0.77.0 |
| G | Testing infrastructure | 4 | 0.79.0 - 0.82.0 |
| I | Documentation and maintainability | 3 | 0.86.0 - 0.88.0 |
| J | Advanced features and reporting | 3 | 0.83.0 - 0.85.0 |

## Category A: Critical bug fixes and reliability

### 001 - v0.59.0 - Harden review-pr against unreachable project paths

**Category:** A (Critical bug fixes and reliability) | **Priority:** P0 | **Status:** PLANNED

- **Objective:** Return structured review errors for paths with no existing ancestor directory or that point at an existing file, while preserving missing-subdirectory support inside an existing Git repository.
- **Problem being solved:** review.repository_project calls next(...) without a default, so a Windows path with no existing ancestor raises an uncaught StopIteration and bypasses the JSON error contract; existing files can also fall through to Git discovery. Existing tests allow a missing project subdirectory that exists in committed trees.
- **Expected improvement:** Search for the nearest existing ancestor safely, reject existing non-directory targets, and keep the directory fallback for missing subdirectories inside a repository.
- **Affected files:** src/fixture_doctor/review.py, tests/test_review_pr.py, README.md, CHANGELOG.md, RELEASE_NOTES.md, src/fixture_doctor/__init__.py
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Replace bare next(...) with an explicit existing-directory check and clear ValueError messages; add regression tests for an unreachable path, an existing file, the preserved missing-subdirectory case, and review-pr text/JSON CLI errors; bump to 0.59.0. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to 0.59.0, add a CHANGELOG.md section headed 0.59.0, and replace RELEASE_NOTES.md with a '# Fixture Doctor v0.59.0' note describing this change.
- **Risk assessment:** Low to moderate: isolated path-resolution change; preserve existing DOS alias, junction and missing-subdirectory tests.
- **Required tests:** tests/test_review_pr.py: existing-file rejection, unreachable-path rejection, preserved missing-subdirectory resolution, and review-pr --report error output; full unittest suite and wheel build. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** review-pr for a path with no existing ancestor or for an existing file exits 2 without a traceback, writes a JSON report with errors populated when --report is used, and still resolves a missing subdirectory inside a real repository.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 002 - v0.60.0 - Keep rename inspection errors structured in review-pr

**Category:** A (Critical bug fixes and reliability) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Guarantee that malformed Git rename paths or path-conversion failures produce an incomplete JSON review report and exit code 2 instead of escaping the error boundary.
- **Problem being solved:** rename_sources performs strict relative_to conversions and assumes each rename record has valid source and destination fields; ValueError from an unexpected Git path is not caught by review().
- **Expected improvement:** Validate decoded rename paths against the selected project before relative_to, convert malformed cases to ValueError, and include them in the caught review error boundary while preserving the existing grouping rules.
- **Affected files:** src/fixture_doctor/review.py, tests/test_review_pr.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add a helper that validates rename records, raises descriptive ValueError for malformed paths, and tests injected invalid -z rename output through direct review() and the CLI report path. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to 0.60.0, add a CHANGELOG.md section headed 0.60.0, and replace RELEASE_NOTES.md with a '# Fixture Doctor v0.60.0' note describing this change.
- **Risk assessment:** Moderate: rename classification affects NEW/EXISTING/RESOLVED counts; keep valid-path grouping byte-compatible.
- **Required tests:** Malformed rename output, path outside the project, truncated NUL records, and all existing rename classification tests. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** Rename inspection failures never raise a traceback; the report remains valid schema 4, errors is non-empty, complete is false, and exit_code is 2.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 003 - v0.61.0 - Write Markdown summaries with parents and LF newlines

**Category:** A (Critical bug fixes and reliability) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Make --markdown-summary create missing parent directories, fail cleanly for existing or redirected destinations, and emit reproducible LF newlines.
- **Problem being solved:** --report creates parents and writes LF JSON, but --markdown-summary fails when its parent directory is absent and uses platform-dependent newline translation.
- **Expected improvement:** Route both outputs through one exclusive-write helper that validates the destination, creates parents, forces UTF-8 and LF, and preserves REPORT_ERROR/SUMMARY_ERROR exit code 2 behaviour.
- **Affected files:** src/fixture_doctor/cli.py, tests/test_fixture_doctor.py, README.md, CHANGELOG.md, src/fixture_doctor/__init__.py, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Extract write_new_text(path, text) with an alternate-data-stream guard, parent creation and exclusive open; use it for JSON reports and Markdown summaries; add nested-path, existing-destination and write-error tests. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to 0.61.0, add a CHANGELOG.md section headed 0.61.0, and replace RELEASE_NOTES.md with a '# Fixture Doctor v0.61.0' note describing this change.
- **Risk assessment:** Low: focused output-path fix; preserve existing exit codes and report bytes.
- **Required tests:** Nested summary destination, existing file, Windows colon/ADS guard, newline bytes, and no partial output on failure. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** The documented command creates parent directories for --markdown-summary, writes LF line endings, exits 2 with SUMMARY_ERROR for invalid destinations, and leaves all existing report output unchanged.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 004 - v0.62.0 - Make check-all discovery survive unreadable and vanishing entries

**Category:** A (Critical bug fixes and reliability) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Report incomplete project discovery instead of crashing when a directory disappears or cannot be listed while check-all walks a repository.
- **Problem being solved:** projects.discover calls iterdir, lstat and is_dir without per-entry error handling; concurrent removals or permission errors abort the whole command and can hide already discovered projects.
- **Expected improvement:** Catch OSError per directory and entry, record an incomplete-discovery error with the affected relative path, continue scanning readable subtrees, and return exit code 2 when discovery was incomplete.
- **Affected files:** src/fixture_doctor/projects.py, src/fixture_doctor/shards.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add an error collection list to discover, skip unreadable children, carry discovery errors into check-all JSON and shard validation, and mock PermissionError/FileNotFoundError on entries. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to 0.62.0, add a CHANGELOG.md section headed 0.62.0, and replace RELEASE_NOTES.md with a '# Fixture Doctor v0.62.0' note describing this change.
- **Risk assessment:** Low to moderate: changes discovery output shape additively; preserve existing report fields and project ordering.
- **Required tests:** Unreadable subdirectory, vanished child between listing and lstat, root permission error, normal discovery, and shard merge rejecting incomplete discovery. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** check-all does not raise an uncaught OSError; it exits 2, reports every discovery error, preserves readable project results, and shard tooling refuses to merge an incomplete shard as complete.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 005 - v0.63.0 - Bound desktop and web probe output growth

**Category:** A (Critical bug fixes and reliability) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Prevent noisy or malicious exported games from filling disks or memory during test-desktop and test-web probes.
- **Problem being solved:** test-desktop writes the child's full stdout/stderr to an unbounded log file and test-web accumulates unbounded failed requests and page errors; a looping game or asset failure can exhaust resources before timeout.
- **Expected improvement:** Cap captured output and failure lists with explicit truncation markers, stop reading beyond the cap while keeping the process deadline, and report truncation in JSON.
- **Affected files:** src/fixture_doctor/desktop.py, src/fixture_doctor/web.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Stream desktop output through a bounded buffer and cap the on-disk log; cap web failed_requests and page_errors with explicit omission counters; add tests for a script that floods output, normal readiness detection, and existing desktop/web behavior. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.63.0.
- **Risk assessment:** Moderate: truncation must not hide the readiness line; test line boundaries around the cap.
- **Required tests:** Flooding child output, readiness line after the cap, normal desktop pass/crash/timeout, web request-failure cap, and memory not growing with output. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** Probes still finish within their timeout, JSON stays bounded and valid, ready detection remains exact, and truncation is explicitly reported rather than silently dropping data.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 020 - v0.78.0 - Validate saved reports before converters consume them

**Category:** A (Critical bug fixes and reliability) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Give html-report, sarif, merge-shards and matrix-report consistent report shape validation with clear exit code 2 diagnostics for malformed or unsupported inputs.
- **Problem being solved:** Converters assume saved JSON reports have the expected object shape and schema_version, so malformed or incompatible reports can raise raw KeyError/TypeError tracebacks or be silently misread.
- **Expected improvement:** Add a small shared validation helper (new src/fixture_doctor/report_input.py or equivalent local function) that requires a JSON object, supported integer schema_version, required lists/fields and field types, rejects unsupported schema versions with migration guidance, and have each converter exit 2 with its existing error prefix instead of a traceback.
- **Affected files:** src/fixture_doctor/report_input.py, src/fixture_doctor/html_report.py, src/fixture_doctor/sarif.py, src/fixture_doctor/shards.py, src/fixture_doctor/matrix_report.py, tests/test_fixture_doctor.py, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Centralize report loading/validation in a new stdlib-only helper module, call it from each converter before use, preserve existing output for valid inputs, document the validation rules, and add malformed fixtures for every converter. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.78.0.
- **Risk assessment:** Low: input validation only; ensure additive fields remain accepted by ignoring unknown keys.
- **Required tests:** tests/test_fixture_doctor.py covers non-object JSON, missing groups/lists, wrong field types, unsupported schema_version with exit 2 for html-report/sarif/merge-shards/matrix-report, and all existing happy-path converter tests.
- **Acceptance criteria:** Malformed or unsupported report inputs exit 2 with the converter's existing error prefix and no traceback, valid inputs render identically, and all existing converter tests pass.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

## Category C: Performance optimization

### 013 - v0.71.0 - Report opt-in check phase timings

**Category:** C (Performance optimization) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Add check --timings to report stage durations without changing findings, saved reports or exit codes when the flag is absent.
- **Problem being solved:** Users and maintainers optimizing slow scans have no built-in way to see where time goes, and ad-hoc timing patches risk altering output or caching.
- **Expected improvement:** Instrument scan phases (project setup, file discovery/reading, reference checking, UID checks) with time.perf_counter; when --timings is passed, print a compact timings section to stderr in text mode and add a 'timings' object with stage seconds and total to JSON output/report; omit all timing fields and stderr output otherwise.
- **Affected files:** src/fixture_doctor/scan.py, src/fixture_doctor/cli.py, docs/PERFORMANCE.md, tests/test_fixture_doctor.py, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add an optional timings collector to Scan/scan(), gate output on a new --timings flag, keep timings out of findings, fingerprints and cache keys, document the flag in docs/PERFORMANCE.md, and test absence by default plus presence and identical findings with the flag. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.71.0.
- **Risk assessment:** Low: timing can be noisy; document single-run measurements and avoid asserting exact durations in tests.
- **Required tests:** tests/test_fixture_doctor.py verifies no timing output or JSON field by default, JSON timings keys and nonnegative numeric values with --timings, stderr timing lines in text mode, and identical findings and exit codes across timed and untimed runs. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** check --timings reports per-stage durations to stderr (text) or JSON (json/report) with nonnegative numbers, default output is byte-identical to before, and findings/cache behavior are unchanged.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 014 - v0.72.0 - Write the incremental cache only when entries change

**Category:** C (Performance optimization) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Avoid rewriting an unchanged static parse cache and ensure atomic replacement cleans up temporary files on failure.
- **Problem being solved:** Cache.save always rewrites the cache file even when every declaration is unchanged, causing needless disk writes and mtime churn on warm scans, and serialization order depends on insertion order.
- **Expected improvement:** Serialize entries in sorted key order, skip replace and leave the existing file untouched when serialized content equals the existing valid payload, and always clean up partial temporary files on write/replace failures.
- **Affected files:** src/fixture_doctor/cache.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add a deterministic payload serializer in cache.py, compare with existing file content before writing, skip replacement on no-op saves, keep atomic NamedTemporaryFile + os.replace semantics for changes, clean temp files on exceptions, and add tests for unchanged mtime, changed content rewrite and cleanup after failed replace. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.72.0.
- **Risk assessment:** Low: cache compatibility changes require rejecting older format via existing header check.
- **Required tests:** tests/test_fixture_doctor.py covers warm-scan cache mtime unchanged, changed source rewriting atomically with sorted entries, invalid cache header still rejected, and failed os.replace leaving no temporary files. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** Repeated warm scans with the same cache leave the cache file and mtime untouched, changed entries rewrite atomically in deterministic order, failures clean up temporary files, and existing cache/incremental tests keep passing.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 015 - v0.73.0 - Add a configurable source size limit to check

**Category:** C (Performance optimization) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Let check skip oversized source files with a clear diagnostic from a default limit configurable with --max-source-bytes, including 0 for unlimited.
- **Problem being solved:** The scanner reads every supported source file fully into memory, so an accidentally huge .gd/.tscn/.tres file can consume large memory or stall CI with no bound.
- **Expected improvement:** Add --max-source-bytes N (positive integer; 0 disables the limit; default 5000000 bytes). Before reading a supported source file, stat its size; if above the limit, record one PARSE_ERROR-severity diagnostic (severity error) naming the file and limit without reading contents. Keep exit code 2 for incomplete analysis, validate invalid values with exit 2, and document the option.
- **Affected files:** src/fixture_doctor/scan.py, src/fixture_doctor/cli.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add a max_source_bytes parameter to scan() with a default limit and validation, check file sizes with lstat before read_bytes, emit one bounded READ_ERROR-equivalent finding for oversized files, wire --max-source-bytes through cli.py including 0 as unlimited, document it, and test boundary sizes and flag validation. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.73.0.
- **Risk assessment:** Low: a wrong default can hide files; choose a large documented default and make incomplete scans exit 2.
- **Required tests:** tests/test_fixture_doctor.py covers a file above the limit reporting one error finding and exit 2, a file exactly at the limit being scanned, --max-source-bytes 0 allowing large files, negative/non-integer flag rejection with exit 2, JSON report compatibility and normal fixtures. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** Oversized supported source files are skipped without being read and produce one clear diagnostic with exit 2, the limit is configurable via --max-source-bytes (0 = unlimited), invalid values exit 2, and normal scans are unchanged.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

## Category D: Security improvements

### 006 - v0.64.0 - Pin all GitHub Actions to full commit SHAs

**Category:** D (Security improvements) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Ensure every workflow action reference, including checkout, setup-python, upload-artifact and new security actions, uses a reviewed 40-character commit SHA.
- **Problem being solved:** review-pr.yml pins actions, but ci.yml uses floating tags for checkout/setup-python and verify-release.yml uses upload-artifact@v4; tag movement can change code executed in CI.
- **Expected improvement:** Replace every tag reference with its verified commit SHA, add an adjacent version comment, and add a test/workflow check rejecting non-SHA uses lines.
- **Affected files:** .github/workflows/ci.yml, .github/workflows/verify-release.yml, .github/workflows/review-pr.yml, tests/test_workflows.py, CONTRIBUTING.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Replace tag references in ci.yml and verify-release.yml with the reviewed 40-character SHAs already used in review-pr.yml: actions/checkout@11d5960a326750d5838078e36cf38b85af677262, actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 and actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02; add a raised stdlib-only tests/test_workflows.py that scans every workflow uses: line and rejects remote refs not pinned to 40 lowercase hex characters; document the pin update process in CONTRIBUTING.md. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.64.0.
- **Risk assessment:** Low: SHA pins can be mistaken or outdated; verify upstream tags and let Dependabot update pins with review.
- **Required tests:** tests/test_workflows.py scans .github/workflows/*.yml, rejects tag or branch refs, accepts local ./ actions, verifies every remote uses: ends in a 40-hex SHA, and confirms the known workflow files remain valid YAML by parsing structure with stdlib text checks. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** Every non-local uses: entry in .github/workflows/*.yml is pinned to a full 40-character commit SHA, no workflow behavior is intended to change, the workflow test fails if any tag reference is reintroduced, and all existing tests plus CI checks still pass.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 007 - v0.65.0 - Add Dependabot configuration

**Category:** D (Security improvements) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Keep pinned Actions and Python build/test dependencies current through reviewed automated pull requests.
- **Problem being solved:** Pinned Actions and build-system requirements age without a scheduled update path; manual updating increases drift and typo risk.
- **Expected improvement:** Add .github/dependabot.yml for github-actions and pip ecosystems with weekly schedules, grouped updates, explicit directories and sensible PR limits.
- **Affected files:** .github/dependabot.yml, tests/test_workflows.py, CONTRIBUTING.md, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Create .github/dependabot.yml with version 2, weekly update entries for the github-actions and pip ecosystems rooted at /, grouped minor/patch updates, documented commit-message prefixes and labels; extend tests/test_workflows.py to assert the configuration structure and document dependency-PR review expectations in CONTRIBUTING.md. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.65.0.
- **Risk assessment:** Low: automated PR volume; group updates and cap open PR count.
- **Required tests:** tests/test_workflows.py verifies dependabot.yml declares version 2, includes github-actions and pip ecosystems with weekly schedules, and keeps action pins updated through reviewed pull requests.
- **Acceptance criteria:** .github/dependabot.yml is present with valid version 2 structure for github-actions and pip, tests enforce the structure, and docs explain how reviewed dependency pull requests are handled.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 008 - v0.66.0 - Scan wheel and ZIP artifacts for accidental credentials

**Category:** D (Security improvements) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Reject wheel and ZIP artifacts containing credential-like content or forbidden credential filenames during verify-artifact checks, without echoing raw secret values.
- **Problem being solved:** verify-artifact checks digests and version metadata but never inspects archive members, so an accidental .env, private key or GitHub token inside a wheel or ZIP would pass verification.
- **Expected improvement:** Add a bounded archive member scan to verify_artifact.py that reports credential_risk in failures with redacted member names and rule labels, capped by member count and member size so hostile archives cannot exhaust memory.
- **Affected files:** src/fixture_doctor/verify_artifact.py, tests/test_fixture_doctor.py, docs/RELEASING.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Scan wheel and ZIP member names for forbidden credential files (.env, id_rsa, id_ed25519, .pem, .key, .pfx, .p12) and scan bounded text/binary member content for conservative GitHub token and private-key patterns; cap inspected members and bytes, add a credential_scan summary and credential_risk failure without printing raw matches, and cover fake tokens, clean archives and path-safety cases in tests. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.66.0.
- **Risk assessment:** Moderate: false positives block releases; report file names/categories without echoing matched secrets and document allowlist process.
- **Required tests:** tests/test_fixture_doctor.py covers a clean wheel, a wheel containing a fake GitHub token or private key header, a member named .env or id_rsa, oversized members handled within bounds, redacted output, and existing digest/version verification tests.
- **Acceptance criteria:** verify-artifact fails with exit 1 and a credential_risk failure for archives containing credential-like names or content, leaves clean artifacts passing, never echoes the matched secret value, and keeps existing report fields compatible.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

## Category E: CLI and user experience

### 009 - v0.67.0 - Add a quiet output mode to check

**Category:** E (CLI and user experience) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Add a --quiet flag to check that prints only the final aggregate status line while preserving exit codes, stderr diagnostics and --report contents.
- **Problem being solved:** Pipelines and shell scripts that only need pass/fail status must currently use --summary-only or filter output, and there is no concise mode that still reports the final counts line consistently.
- **Expected improvement:** Add check --quiet: in text mode it suppresses finding lines and prints only the final summary line (PASS/FAIL/ERROR with counts); reject combinations with --format json, --format github or --summary-only via argparse error exit 2; keep stderr error prefixes and --report bytes unchanged.
- **Affected files:** src/fixture_doctor/cli.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add the --quiet flag to the check parser, validate incompatible option combinations, route text output through a quiet branch that prints only the summary line, and add tests for PASS, FAIL, ERROR, conflicting formats and unchanged report output. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.67.0.
- **Risk assessment:** Low: output-only change; document the exact emitted line and conflicts with other flags.
- **Required tests:** tests/test_fixture_doctor.py covers quiet PASS/FAIL/ERROR runs, single summary line output, parser rejection with --format json and --format github, stderr diagnostics and identical --report JSON. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** check --quiet prints only the final summary line in text mode, incompatible combinations exit 2 with an argparse message, exit codes and saved reports are unchanged, and documented behavior matches the CLI.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 010 - v0.68.0 - Add a maximum displayed findings limit to check

**Category:** E (CLI and user experience) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Add check --max-findings N to cap displayed finding lines and GitHub annotations while preserving counts, exit codes and complete saved reports.
- **Problem being solved:** Projects with hundreds of findings flood terminal and GitHub annotation output, and --annotations-limit only applies to GitHub format.
- **Expected improvement:** Add --max-findings N (nonnegative integer) for text and github formats; display the first N findings in the existing deterministic order and print a clear '... omitted' counter; reject the flag with json format via parser error; keep --report JSON and Markdown summaries complete.
- **Affected files:** src/fixture_doctor/cli.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add --max-findings to the check parser, validate it is nonnegative and only used with text or github output, slice display in print_text and print_annotations while keeping totals, print an omission line when findings exceed the cap, document interaction with --annotations-limit, and add boundary tests. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.68.0.
- **Risk assessment:** Low: user could mistake truncated output for full list; print explicit omitted count and keep exit status intact.
- **Required tests:** tests/test_fixture_doctor.py covers zero, negative, one, N equal to finding count and N below finding count; verifies omitted counter, unchanged exit code, full --report contents, JSON rejection and GitHub annotation truncation. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** check --max-findings N limits only displayed findings in text and github formats, emits an omission counter when truncated, keeps exit status and saved reports complete, and rejects invalid values with exit 2.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 011 - v0.69.0 - Add summary-only output to check-all

**Category:** E (CLI and user experience) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Add check-all --summary-only so multi-project runs print concise per-project status lines and aggregate totals without listing every finding.
- **Problem being solved:** check-all text mode always prints every finding for every project, which is noisy for CI shard drivers that only need project status.
- **Expected improvement:** Add --summary-only for check-all text mode: print each project's PASS/FAIL/ERROR line and aggregate counts (projects, failing, error, findings); reject with --format json or --shard through PROJECTS_ERROR exit 2; keep exit code max semantics unchanged.
- **Affected files:** src/fixture_doctor/projects.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add the --summary-only flag in projects.py, validate it only applies to text output without --shard, compute aggregate counts from project results, suppress per-finding lines when set, and add tests for mixed pass/fail/error projects plus flag validation. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.69.0.
- **Risk assessment:** Low: display-only; do not hide per-project errors needed to diagnose exit 2.
- **Required tests:** tests/test_fixture_doctor.py covers mixed-status projects, zero-finding projects, incomplete project exit 2, --summary-only with --format json rejection, --summary-only with --shard rejection, and unchanged default text output. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** check-all --summary-only prints per-project statuses and totals without finding lines, preserves exit code semantics, rejects incompatible flags with exit 2, and leaves JSON and default text outputs unchanged.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 012 - v0.70.0 - Add check --fail-on-code policy shortcuts

**Category:** E (CLI and user experience) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Let check fail only for selected diagnostic codes using --fail-on-code CODE[,CODE...] without authoring a rules file.
- **Problem being solved:** Users who only care about specific diagnostic codes must create and maintain a full TOML rules file, even for a single code.
- **Expected improvement:** Add repeatable/comma-separated --fail-on-code to check. Validate every code against the codes the scanner can emit, reject empty or unknown values and combinations with --rules via parser.error/RULES_ERROR exit 2. Treat listed codes as error level and other problem codes as off, include rule_decisions in JSON, and honor --baseline by failing only on new findings of selected codes.
- **Affected files:** src/fixture_doctor/cli.py, src/fixture_doctor/rules.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add a known-code set or validator in scan/rules, parse --fail-on-code values into a policy compatible with rules.explain output, decide precedence by rejecting --rules together with --fail-on-code, apply baseline filtering as with rules, document the option, and add tests for single/multiple/unknown codes, baseline interaction and JSON rule_decisions. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.70.0.
- **Risk assessment:** Moderate: policy precedence could hide findings; document precedence and include effective levels in reports.
- **Required tests:** tests/test_fixture_doctor.py covers a single selected code among mixed findings, multiple codes, unknown code rejection, empty value, combination with --rules, combination with --baseline and inclusion of rule_decisions in JSON output. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** check --fail-on-code CODE fails only when findings with that code are present (excluding baselined existing findings), reports rule_decisions in JSON, rejects unknown codes and --rules combinations with exit 2, and passes all existing rule tests.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

## Category F: New Godot analysis functionality

### 016 - v0.74.0 - Detect case-insensitive path collisions project-wide

**Category:** F (New Godot analysis functionality) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Add an opt-in check --case-collisions scan that reports entries in the same directory whose names collide under Unicode casefolding.
- **Problem being solved:** Two project entries differing only by letter case can coexist on Linux but break Windows/macOS checkouts and Godot imports; current detection only fires when a reference happens to touch the conflicting directory.
- **Expected improvement:** Add --case-collisions to check: during directory traversal build per-directory casefold maps, report a CASE_CONFLICT finding for each colliding group with sorted sibling paths, skip links/reparse points and excluded directories, keep default scans unchanged when the flag is absent, and include findings in text/JSON/report outputs with exit code 1.
- **Affected files:** src/fixture_doctor/scan.py, src/fixture_doctor/cli.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add a case_collisions flag to scan(), collect casefold collisions from the directory entries already listed during traversal, emit deterministic CASE_CONFLICT findings pointing at colliding files/directories, wire --case-collisions in cli.py, document it, and add tests for files, directories, separate directories and default behavior. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.74.0.
- **Risk assessment:** Low to moderate: new diagnostic code and optional flag; report paths with exact cases and avoid duplicate symmetric entries.
- **Required tests:** tests/test_fixture_doctor.py covers two files differing only by case, two directories differing only by case, identical names in different directories not colliding, excluded .git entries ignored, default scan unchanged without the flag, and text/JSON output contents. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** check --case-collisions reports every same-directory casefold collision with deterministic sorted names and exit code 1, default scans without the flag are unchanged, and JSON reports include the findings with existing schema fields.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 017 - v0.75.0 - Validate duplicate ext_resource IDs and malformed resource headers

**Category:** F (New Godot analysis functionality) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Report duplicate ext_resource ids and malformed header attributes in .tscn/.tres files as structured PARSE_ERROR diagnostics instead of silently accepting them.
- **Problem being solved:** The scene/resource header parser ignores duplicate ext_resource id attributes and can accept malformed header fields, leaving broken references unchecked.
- **Expected improvement:** Extend header parsing in scan.py to track ext_resource ids per file, report PARSE_ERROR for duplicate ids and malformed/unquoted header attributes (while continuing to handle valid multi-line headers, TRES comments and existing syntax), and keep exit code 2 for incomplete analysis.
- **Affected files:** src/fixture_doctor/scan.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Inspect the current declarations() header grammar, add explicit validation for duplicate ext_resource id= values and malformed attribute tokens, emit one PARSE_ERROR per malformed header or duplicate id without crashing, document supported header syntax, and add fixtures for each error plus valid edge cases. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.75.0.
- **Risk assessment:** Moderate: stricter parsing could reject valid Godot syntax; limit to documented single-line resource headers and test representative fixtures.
- **Required tests:** tests/test_fixture_doctor.py covers duplicate ext_resource id, missing id, duplicate attribute, unquoted path, trailing garbage, multi-line valid headers, TRES comments and existing parse-error tests. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** Duplicate ext_resource IDs and malformed header attributes produce PARSE_ERROR findings with exit code 2, valid multi-line headers and comments still parse identically, and all existing scene/resource tests pass.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 018 - v0.76.0 - Check .gdextension extension library paths

**Category:** F (New Godot analysis functionality) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Include Godot 4 .gdextension configuration files in static reference checks for their library path entries and include them in the dependency graph.
- **Problem being solved:** .gdextension files declare native library paths that can be missing, mis-cased or machine-specific, but the scanner currently ignores them.
- **Expected improvement:** Treat .gdextension files as supported sources, tokenize [libraries] section entries while ignoring comments and other sections, validate res:// paths with the existing reference checker (preserving generic path rules), ignore platform identifiers and non-res:// library names as out-of-scope without failing, and feed entries into the dependency graph.
- **Affected files:** src/fixture_doctor/scan.py, src/fixture_doctor/graph.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add .gdextension suffix handling and a declaration parser in scan.py, reuse check_reference for library path values, include entries in result.references for graph/dependents, document the coverage and limits, and add tests for valid, missing, mis-cased, non-res:// and malformed configs. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.76.0.
- **Risk assessment:** Moderate: .gdextension format is platform-rich; restrict to quoted res:// values and ignore dynamic library naming conventions.
- **Required tests:** tests/test_fixture_doctor.py covers valid res:// library, missing library, case mismatch, non-res:// library name treated as scope, malformed section/value lines, comments and graph/dependents inclusion. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** .gdextension library paths are checked with existing reference diagnostics and exit semantics, dependency graph output includes them, comments and non-library sections are ignored, and all existing tests pass.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 019 - v0.77.0 - Check plugin.cfg icon paths and malformed plugin lines

**Category:** F (New Godot analysis functionality) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Validate the optional icon path in addons/**/plugin.cfg and treat malformed plugin.cfg script/icon lines as parse errors while keeping activity semantics.
- **Problem being solved:** plugin.cfg checking currently validates only the script key and silently accepts malformed lines and broken optional icon references.
- **Expected improvement:** Extend plugin_declarations to tokenize key=value lines for script and icon, validate icon paths with the existing reference checker, report PARSE_ERROR for malformed or duplicate script/icon lines, preserve active/inactive/unknown scope downgrades, and keep UID/import handling unchanged.
- **Affected files:** src/fixture_doctor/scan.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Update plugin.cfg tokenization in scan.py to handle script and icon keys, reject malformed or duplicate lines, use existing path resolution for relative icon values, keep reference_type plugin.* for activity handling, document the supported keys, and add tests for valid/missing icon, malformed lines, duplicates and existing activity cases. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.77.0.
- **Risk assessment:** Low: extends existing parser; ensure duplicate-key handling does not reject legitimate plugin.cfg files observed in the wild.
- **Required tests:** tests/test_fixture_doctor.py covers missing icon, valid relative icon, inactive plugin keeping scope severity, malformed plugin.cfg lines, duplicate keys and existing script/activity tests. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** plugin.cfg icon paths are checked like script paths, malformed or duplicate script/icon lines yield structured PARSE_ERROR diagnostics, inactive/unknown add-ons keep documented scope behavior, and existing add-on tests pass.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

## Category G: Testing infrastructure

### 021 - v0.79.0 - Convert pytest-style upgrade tests to unittest

**Category:** G (Testing infrastructure) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Rewrite the five tests/test_upgrade_*.py functions as unittest.TestCase tests so standard unittest discovery actually executes them without pytest installed.
- **Problem being solved:** The upgrade regression files define module-level functions taking tmp_path/capsys fixtures; python -m unittest discover imports the modules but collects zero tests, so CI has never executed these five checks.
- **Expected improvement:** Convert each upgrade test into a unittest.TestCase class under tests/ using tempfile.TemporaryDirectory and contextlib.redirect_stdout instead of pytest fixtures, keeping the same flags and assertions, so unittest discovery reports five additional passing tests on Windows and Linux.
- **Affected files:** tests/test_upgrade_1.py, tests/test_upgrade_2.py, tests/test_upgrade_3.py, tests/test_upgrade_4.py, tests/test_upgrade_5.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Convert each test_upgrade_N.py file into a unittest.TestCase using tempfile and redirect_stdout with no pytest dependency, preserve each test's CLI flags and exit/output assertions, run python -m unittest discover -s tests -v to confirm five additional tests run, and document the corrected test coverage. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.79.0.
- **Risk assessment:** Low: test-only conversion; ensure temporary directories and stdout/stderr capture isolate each test.
- **Required tests:** python -m unittest discover -s tests -v collects and passes all five former upgrade tests without pytest installed, and each rewritten test still asserts its expected exit code and output substring. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** unittest discover reports five more executed tests than before (no pytest fixture functions remain in tests/test_upgrade_*.py), all five pass locally and in CI, and no production behavior changes.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 022 - v0.80.0 - Add CLI help and version smoke tests

**Category:** G (Testing infrastructure) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Add tests/test_cli_contract.py covering top-level help/version, --guide, every subcommand --help, and representative invalid-argument handling through the real CLI entry point.
- **Problem being solved:** CLI parser changes can break subcommand help or argument error handling without any test noticing until users hit it.
- **Expected improvement:** Create stdlib-only contract tests invoking fixture_doctor.cli.main with captured stdout/stderr, asserting exit codes, expected subcommand names, no uncaught SystemExit for normal help/version paths, exit 2 for unknown subcommand or invalid choice values, and consistency between the parser's registered subcommands and the dispatch chain.
- **Affected files:** tests/test_cli_contract.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Add tests/test_cli_contract.py that dynamically enumerates registered subcommands, runs --help for each module via fixture_doctor.cli.main with redirected streams, checks --version, --guide, missing required args and invalid --format values, and records the stable subcommand list; run discovery to verify. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.80.0.
- **Risk assessment:** Low: test-only; keep expected command list synchronized when features are added.
- **Required tests:** tests/test_cli_contract.py covers top-level --help/--version, --guide, every subcommand --help, missing required arguments returning exit 2, unknown subcommand, invalid --format values and subcommand registration consistency.
- **Acceptance criteria:** tests/test_cli_contract.py passes under unittest discovery, fails if a subcommand loses --help registration or returns an unexpected error code, and requires no new dependencies.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 023 - v0.81.0 - Add JSON report schema stability contract tests

**Category:** G (Testing infrastructure) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Lock the required fields, types and additive schema evolution of check, review-pr, verify-clone, baseline, check-all, shard, SARIF and HTML-input reports in contract tests and docs/SCHEMAS.md.
- **Problem being solved:** Report schema versions and required fields are spread across emitters and tests, so accidental field removal or type changes can slip through.
- **Expected improvement:** Create tests/test_report_schemas.py that generates representative reports from commands/fixtures and asserts required top-level keys, types, schema_version values and additive-field tolerance; document each schema version and compatibility rule in docs/SCHEMAS.md and link it from README.md.
- **Affected files:** tests/test_report_schemas.py, docs/SCHEMAS.md, README.md, docs/PILOT.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Write contract tests covering check schema 4, review-pr schema 4, verify-clone, baseline, check-all/shard schema 1, SARIF 2.1.0 and HTML input expectations using real CLI invocations or fixtures; write docs/SCHEMAS.md documenting required fields, types and additive policy; link docs from README.md; run the full suite. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.81.0.
- **Risk assessment:** Moderate: over-strict schemas can block additive fields; allow additionalProperties for objects by default and version breaking changes.
- **Required tests:** tests/test_report_schemas.py verifies valid command output satisfies each contract, missing required fields or wrong types fail the contract helper, unknown additive fields are accepted per policy, and schema_version values match the documentation.
- **Acceptance criteria:** Contract tests lock current report shapes and pass in CI, docs/SCHEMAS.md accurately lists each schema and compatibility rule, and existing commands are unchanged.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 024 - v0.82.0 - Add packaging content regression tests

**Category:** G (Testing infrastructure) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Add tests/test_packaging.py that builds a wheel from the repository and asserts required modules, package data, entry point and version metadata, plus sdist content checks when build tooling is available.
- **Problem being solved:** Packaging mistakes such as missing data files, lost console scripts or stale version metadata are only discovered after a release is published.
- **Expected improvement:** Build a wheel into a temporary directory with pip wheel --no-deps, inspect zip members and METADATA/entry_points for all required runtime modules and data files, assert version matches fixture_doctor.__version__, and when the build module is importable additionally build and inspect the sdist PKG-INFO and file list; skip only the sdist sub-check when build tooling is absent.
- **Affected files:** tests/test_packaging.py, .github/workflows/ci.yml, pyproject.toml, MANIFEST.in, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Implement tests/test_packaging.py using tempfile and subprocess, verify wheel content, console script entry point, package data and dynamic version; conditionally build sdist with python -m build when available and check PKG-INFO/MANIFEST contents; ensure CI runs it via unittest discovery and document the checks. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.82.0.
- **Risk assessment:** Low: building archives adds seconds and depends on setuptools; pin build requirement and keep local optional test skip explicit.
- **Required tests:** tests/test_packaging.py builds a wheel, asserts every src/fixture_doctor module and data file is present, checks METADATA version and console entry point, and validates sdist members when build is importable.
- **Acceptance criteria:** Packaging regression tests run under unittest discovery, pass locally and in CI, fail when a required module/data file or entry point is missing, and leave repository build outputs untouched.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

## Category I: Documentation and maintainability

### 028 - v0.86.0 - Rewrite release notes docs to match the public release history

**Category:** I (Documentation and maintainability) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Replace the stale docs/RELEASES.md with an accurate summary of public releases through the current version, and add tests/test_docs.py checking version consistency.
- **Problem being solved:** docs/RELEASES.md stops at old 0.7.0 releases and contains stale publication-unverified statements that contradict the real release history.
- **Expected improvement:** Inventory CHANGELOG.md sections and public tags, rewrite docs/RELEASES.md with an accurate per-version summary grouped by release range and links to CHANGELOG.md, remove obsolete claims, and add tests/test_docs.py asserting the latest release heading in docs matches fixture_doctor.__version__ and stale text is absent.
- **Affected files:** docs/RELEASES.md, CHANGELOG.md, tests/test_docs.py, README.md, src/fixture_doctor/__init__.py, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Inspect CHANGELOG.md and git tags, rewrite docs/RELEASES.md chronologically in concise ranges while preserving all release history references, add tests/test_docs.py checking version headings and absent stale claims, and link the doc from README.md. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.86.0.
- **Risk assessment:** Low: historical summarization can omit nuance; keep detailed history in CHANGELOG and link rather than rewrite facts.
- **Required tests:** tests/test_docs.py asserts docs/RELEASES.md exists, its latest version heading matches fixture_doctor.__version__, every CHANGELOG version through current appears or is covered by an explicit range, and stale 'unverified' publication text is absent.
- **Acceptance criteria:** docs/RELEASES.md accurately reflects the public release history through the current version, version tests pass locally and in CI, and stale contradictory text is gone.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 029 - v0.87.0 - Document report schemas and compatibility policy

**Category:** I (Documentation and maintainability) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Add docs/SCHEMAS.md describing every JSON report command, its schema_version, required fields, optional/additive fields, exit codes and the compatibility policy for consumers.
- **Problem being solved:** Consumers must read scattered source and tests to learn report schemas and which changes are backward-compatible.
- **Expected improvement:** Write docs/SCHEMAS.md covering check, review-pr, verify-clone, baseline, check-all, shards, matrix-report, SARIF input/output, html-report inputs and verify-artifact; document additive-only evolution, required vs optional fields, exit code meanings and migration guidance; link it from README.md, docs/PILOT.md and docs/RELEASES.md; extend tests/test_docs.py to assert every report command has a schema section and matches schema_version tests.
- **Affected files:** docs/SCHEMAS.md, README.md, docs/PILOT.md, docs/RELEASES.md, tests/test_docs.py, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Derive field tables from current emitters and tests, write docs/SCHEMAS.md with a section per report command, document compatibility rules, link from public entry points, and add doc tests verifying command coverage and schema versions. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.87.0.
- **Risk assessment:** Low: docs can drift from code; derive tables manually from tests/schemas and run docs checks in CI.
- **Required tests:** tests/test_docs.py verifies docs/SCHEMAS.md has a section for every report-producing command, listed schema versions match the contract tests/source, compatibility policy and exit codes are documented, and added relative links resolve.
- **Acceptance criteria:** docs/SCHEMAS.md documents all report schemas and the additive compatibility policy accurately, links resolve, doc tests pass, and no command behavior changes.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 030 - v0.88.0 - Document the security model and trust boundaries

**Category:** I (Documentation and maintainability) | **Priority:** P1 | **Status:** PLANNED

- **Objective:** Add docs/SECURITY_MODEL.md classifying every CLI command as static, Git-reading or trusted code execution, with required permissions, token handling and out-of-scope risks.
- **Problem being solved:** Users cannot easily tell which commands are offline/static and which execute trusted project code, browser binaries or Docker, or what permissions workflows require.
- **Expected improvement:** Write docs/SECURITY_MODEL.md classifying all current subcommands, listing data read, subprocesses/Git/network activity, required permissions, output trust assumptions and known limits; revise SECURITY.md support table if needed; link the doc from README.md, SECURITY.md and docs/GITHUB_ACTIONS.md; add tests/test_docs.py checks that every registered subcommand appears in the classification and workflow permissions stay read-only.
- **Affected files:** docs/SECURITY_MODEL.md, SECURITY.md, README.md, docs/GITHUB_ACTIONS.md, tests/test_docs.py, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Audit cli.py and modules for subprocess, network, file-write and Git operations, write the trust classification table and workflow permission summary, update SECURITY.md to match actual practice without unsupported claims, add doc tests comparing subcommands and workflow permissions, and link from entry points. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.88.0.
- **Risk assessment:** Low: security docs require honest limits; avoid implying sandboxing that does not exist and review with the code when commands change.
- **Required tests:** tests/test_docs.py asserts every registered CLI subcommand appears in docs/SECURITY_MODEL.md, commands that run subprocesses/network/Git are marked accordingly, workflow files keep read-only permissions, and no unsupported absolute security guarantees are claimed. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** docs/SECURITY_MODEL.md accurately classifies every subcommand, workflow permissions and trust boundaries are documented and checked by tests, docs links resolve, and no code behavior changes.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

## Category J: Advanced features and reporting

### 025 - v0.83.0 - Verify sdist tar.gz embedded version metadata

**Category:** J (Advanced features and reporting) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Extend verify-artifact to read and report embedded PKG-INFO version metadata from Python source distribution tar.gz archives.
- **Problem being solved:** verify-artifact returns embedded_version null for .tar.gz sdist files, so a mismatched or malformed sdist version cannot be caught by the command.
- **Expected improvement:** Add tarfile support to embedded_version for .tar.gz: locate exactly one regular top-level */PKG-INFO within size limits, reject links/device members and duplicate PKG-INFO, parse email metadata for Version, preserve existing wheel/ZIP behavior, and keep provenance as metadata_claim_only.
- **Affected files:** src/fixture_doctor/verify_artifact.py, tests/test_fixture_doctor.py, docs/PILOT.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Implement a bounded tarfile reader in verify_artifact.py for .tar.gz archives, validate member count/type/size, parse PKG-INFO version, return version_mismatch failures as for wheels, document sdist support and provenance limits, and add fixtures built in tests. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.83.0.
- **Risk assessment:** Low: tar handling can be risky; use tarfile data extraction disabled, strict member validation and size caps.
- **Required tests:** tests/test_fixture_doctor.py covers valid sdist metadata match and mismatch, malformed or oversized archive rejection, duplicate PKG-INFO, symlink/traversal members, and existing wheel/ZIP tests. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** verify-artifact reports embedded_version and version_mismatch correctly for valid and mismatched sdists, rejects malformed archives with exit 2 ARTIFACT_ERROR, keeps wheel/ZIP behavior unchanged, and documents the claim-only provenance.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 026 - v0.84.0 - Add JUnit XML output for check reports

**Category:** J (Advanced features and reporting) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Add a junit-report command that converts a saved check JSON report into a deterministic JUnit XML file for CI test-report displays.
- **Problem being solved:** CI systems consume JUnit XML, but Fixture Doctor only emits text, JSON, Markdown and SARIF, so check results cannot appear in JUnit dashboards.
- **Expected improvement:** Add a junit-report INPUT --output PATH command: validate the check report shape/schema_version 4 (exit 2 JUNIT_ERROR for malformed input), map each finding to a testcase with failure/error elements according to severity, include a summary testsuite with counts and tool version, escape all untrusted strings via xml.etree.ElementTree, and write a new output file exclusively (reject existing paths, exit 2).
- **Affected files:** src/fixture_doctor/junit_report.py, src/fixture_doctor/cli.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Create junit_report.py with add_command/run_cli, register it in cli.py, validate input object and finding fields, build XML with xml.etree.ElementTree, write with exclusive creation and UTF-8 declaration, document the command and mapping, and add tests parsing generated XML and malformed inputs. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.84.0.
- **Risk assessment:** Low: mapping arbitrary projects/findings to tests is semantic; document grouping and avoid embedding secrets beyond existing report data.
- **Required tests:** tests/test_fixture_doctor.py covers check PASS/FAIL/ERROR reports, finding severity mapping to failure/error, XML escaping of unusual paths, existing output path rejection, malformed input exit 2 and well-formed XML parsing. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** junit-report writes well-formed JUnit XML reflecting report status and findings, escapes untrusted data, rejects malformed inputs and existing destinations with exit 2 and no partial file, and all existing tests pass.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.

### 027 - v0.85.0 - Render HTML dashboards for check-all and merged shard reports

**Category:** J (Advanced features and reporting) | **Priority:** P2 | **Status:** PLANNED

- **Objective:** Extend html-report to accept check-all and merged-shard JSON reports, rendering per-project status cards, aggregate totals and section filtering while keeping check/review/matrix output unchanged.
- **Problem being solved:** html-report only understands single-project check, review-pr and CI matrix reports; multi-project check-all and merged shard outputs cannot be viewed offline.
- **Expected improvement:** Detect check-all/merged-shard reports (schema_version 1 with projects list and exit_code), validate each project entry, render a dashboard with aggregate counts by exit status, per-project cards with finding counts and escaped project paths, preserve interactive search/section filtering and XSS-safe escaping, and exit 2 with HTML_ERROR for malformed multi-project input.
- **Affected files:** src/fixture_doctor/html_report.py, tests/test_fixture_doctor.py, README.md, src/fixture_doctor/__init__.py, CHANGELOG.md, RELEASE_NOTES.md
- **Dependencies:** Python 3.12+ standard library; existing unittest suite; GitHub Actions CI.
- **Implementation plan:** Extend html_report.render with a projects branch using explicit shape validation, add grouped sections and counts for check-all reports, keep existing check/review/matrix branches byte-compatible, document supported inputs, and add dashboard and XSS tests. Update README.md and related docs for the new behavior, bump __version__ in src/fixture_doctor/__init__.py to {version}, add a CHANGELOG.md section headed {version}, and replace RELEASE_NOTES.md with a '# Fixture Doctor v{version}' note describing this change. Release version: 0.85.0.
- **Risk assessment:** Moderate: more DOM and trusted report data; preserve strict CSP, escape all repository strings and keep single-report output structure stable.
- **Required tests:** tests/test_fixture_doctor.py covers multi-project dashboard counts, status groups, filtering markup, malicious project names/findings escaped, incomplete project status visible, malformed report exit 2, and existing single-project/review/matrix HTML tests unchanged. Version/changelog/release-notes consistency is enforced by the controller.
- **Acceptance criteria:** html-report accepts valid check-all and merged shard reports and produces a filterable offline dashboard with totals and escaped content, malformed inputs exit 2, and existing HTML outputs are preserved.
- **Rollback strategy:** Revert the focused commit or close the pull request without merging. No published report schema or exit-code contract is changed without a documented migration.
