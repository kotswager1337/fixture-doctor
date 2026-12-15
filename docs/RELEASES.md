# Release notes

All entries describe locally prepared releases. Publication and GitHub Actions execution have yet to be verified.

## 0.7.0

Compare committed Godot trees for new, existing and resolved findings, with a staged local demo and a read-only GitHub PR workflow.

## 0.6.0

Verify a fresh GitHub clone with Git dependencies, static analysis, a headless import and a short startup probe.

## 0.5.0

GitHub Actions mode produces line-level annotations for supported findings. It uses workspace-relative paths for inline locations and retains the existing exit codes. This release also adds the CI build, contribution templates, and policies for publication.

## 0.4.0

JSON output can be sent directly to standard output with `--format json`. It has the same schema as a saved report and keeps the existing exit codes.

## 0.3.0

The scanner checks scenes and scripts in the `[autoload]` section of `project.godot`, including values prefixed with the singleton marker. Malformed entries are reported while the rest of the scan continues.

## 0.2.0

The path checker reports reserved Windows device names, prohibited characters, and trailing dots or spaces before looking for a resource on disk.

## 0.1.0

The initial release checks Godot 4 external resources, the startup scene, and the project icon for missing files, case differences, or local machine paths. It includes a text summary, a JSON report, and two synthetic demo projects.
