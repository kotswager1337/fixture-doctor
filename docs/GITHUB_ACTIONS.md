# Install the PR check

1. Copy .github/workflows/review-pr.yml from this release into the same path in a public GitHub Godot repository.
2. In Settings > Secrets and variables > Actions > Variables, set FIXTURE_DOCTOR_COMMIT to a reviewed full commit SHA from the Fixture Doctor repository. The default source repository is kotswager1337/fixture-doctor. Override FIXTURE_DOCTOR_REPOSITORY only for a trusted mirror.
3. For a nested project, set GODOT_PROJECT_DIR to its directory relative to the repository. The default is the repository root.
4. Open a test PR that removes a referenced resource. Confirm **Godot resource regressions** fails and the godot-pr-review artifact contains the base and test merge SHA and a NEW finding. Restore the resource and confirm the check passes.
5. Under Settings > Rules > Rulesets or the target branch protection rule, require **Godot resource regressions** before merging. Review changes to .github/workflows with an approved maintainer, and verify any cloned workflow uses the intended runner and permissions.

The check installs only the pinned Fixture Doctor revision, and all actions are pinned. The PR supplies Git objects, and Godot does not run. The job checks both test merge parents and uses the event's base and merge commit IDs. Reports are kept when review completes with a failure. The fetch uses a public repository URL. This template is for pull_request merge checks. Repositories using a merge queue need a separate merge_group configuration.

See [GitHub's event documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows) and [required status check guidance](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks).
