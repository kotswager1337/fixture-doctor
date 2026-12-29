# First deployment

## Installation

Use Python 3.12 or newer and Git. For fresh-clone verification, install Git LFS. In a new virtual environment, install the release wheel with `python -m pip install --no-deps <wheel>`. Run `fixture-doctor --version` and `fixture-doctor check ./examples/pass --format github` from the extracted sources for a smoke test.

For Windows, the venv interpreter is `.venv/Scripts/python.exe`. For Linux, use `.venv/bin/python`. Activate the venv before using console commands or specify the console executable and interpreter explicitly.

## Two complete demos

Run `python examples/release_demos.py --reports demo-reports` from the extracted sources. The demo harness validates the expected exit codes and required diagnostics. It runs both cases against local, synthetic Git repositories created for the demonstration. The reports directory must be new.

- Fresh clone: the author had assets/player.svg, but a .gitignore rule kept it out of the selected commit. The clone report identifies the missing texture in main.tscn and records the resource-stage failure. No Godot execution is requested.
- Pull request: the test merge removes a texture while scenes/hospital.tscn is unchanged. The PR report contains the base and test merge IDs, one NEW finding, the EXISTING finding, and an impact chain naming the unchanged scene.

## First PR from a clean checkout

1. Install the wheel in a new virtual environment as shown above and verify
   fixture-doctor --version. Make sure Git can create commits for a demo.
2. Run python examples/pilot_demo.py onboarding --reports evidence-onboarding.
   The demo creates a fresh Git repository, proposes a review workflow and
   confirms that Git can apply the proposed patch.
3. Inspect the two JSON reports in evidence-onboarding. Each records the exact
   base and head commit. The rejected state has a missing texture and a
   dependency chain to hospital.tscn. The repaired state passes.
4. In your own repository, run fixture-doctor init-ci with the project path and
   full reviewed Fixture Doctor commit. Follow GITHUB_ACTIONS.md to install the
   workflow and repository variables, then run a test PR before making it required.

## Use it in your repository

Start with `fixture-doctor check ./game`. If you need a baseline for existing findings, explicitly generate and review it before committing. Then follow [Install the PR check](GITHUB_ACTIONS.md) and open a test PR before requiring the check.

Report consumers should check schema_version for each command. In this release, check, verify-clone and review-pr use schema 4, with command-specific fields. The new commands use schema 1. Scan results use exit codes 0 (pass), 1 (finding) and 2 (incomplete analysis or invalid invocation). The built-in help lists each command's arguments.

Retain the onboarding evidence directory outside the project. Its two JSON
files identify the failing and repaired revisions created by the demo.
Use the report exit code and the head commit to check that the intended
revision was diagnosed in each run.
