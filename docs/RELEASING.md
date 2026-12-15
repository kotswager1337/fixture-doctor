# Preparing a GitHub release

Fixture Doctor 0.1.0 through 0.7.0 are verified local snapshots. Read the [release notes](RELEASES.md) and [changelog](../CHANGELOG.md). The working tree includes the current source, build metadata, tests, and synthetic demos. In the local workspace, the snapshot index points to full source copies and their verification logs. The full snapshots are Git-ignored for GitHub publication.

1. Fill in the year and actual copyright holder in [LICENSE](../LICENSE). Set a private moderation contact in [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md).
2. Use a GitHub repository rooted at the Fixture Doctor project. Review the files staged for publication. Keep the surrounding workspace, local builds, verification environments, and snapshot copies out of the public tree.
3. Configure and verify private vulnerability reporting, then update [SECURITY.md](../SECURITY.md) to reflect the active channel. Confirm both operating systems pass in the GitHub Actions matrix.
4. Build the first public release from the commit containing that version's code. For instance, after reviewing the committed 0.7.0 code, create an annotated tag with `git tag -a v0.7.0 -m "Fixture Doctor 0.7.0"`. Publish the tag to the chosen repository and create a GitHub Release from that tag. Use the corresponding release notes and attach the wheel and source distribution built from that commit.
5. To publish older snapshots as releases, first import each snapshot's source as its own commit and tag that commit with the matching version. Label these as imports of verified local snapshots. A tag on the current code should only identify the current version. An archived snapshot can also be attached as a separate download.

The local demos and SVG assets were made for Fixture Doctor. The package uses the Python standard library at runtime. The build backend and CI actions are external tooling and are referenced as dependencies.
