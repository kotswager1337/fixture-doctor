# Public Godot regression corpus

Install the wheel before running this check. Set up a fresh checkout with Git:

```powershell
New-Item -ItemType Directory corpus/compact -Force
git -C corpus/compact init
git -C corpus/compact remote add origin https://github.com/godotengine/godot-demo-projects.git
git -C corpus/compact config remote.origin.promisor true
git -C corpus/compact config remote.origin.partialclonefilter blob:none
git -C corpus/compact fetch --filter=blob:none --depth=1 origin 64e8cd6dd1495acf1dfa1461d632b9b18abeab0e
git -C corpus/compact sparse-checkout set 2d/platformer 3d/kinematic_character 2d/physics_platformer gui/control_gallery
git -C corpus/compact -c filter.lfs.smudge= -c filter.lfs.required=false checkout --detach FETCH_HEAD
python examples/run_public_corpus.py corpus
```

The pinned [upstream Godot demos](https://github.com/godotengine/godot-demo-projects/tree/64e8cd6dd1495acf1dfa1461d632b9b18abeab0e) include a scene-heavy 2D platformer (30 files, 72 references), a 3D character demo (8 files, 14 references), and a physics platformer (16 files, 41 references). The static rules reported no problems in this run. These observations cover the scanner's current scope. The corpus uses file presence and does not check the materialized contents of Git LFS assets or execute Godot.

For reproducible negative cases, run `python examples/release_demos.py`. These first-party fixtures remove an ignored texture from a fresh clone and remove an asset referenced by an unchanged scene on a test PR. The upstream check produced no confirmed defects to reproduce.

To reproduce the published counts exactly, use the v0.29.0 wheel. Newer analyzer versions cover additional formats and can be compared using --observe.

## Negative cases from the pinned projects

Run the following command against the same checkout.

```powershell
python examples/run_public_corpus.py corpus --mutations
```

The runner copies each project to a temporary directory, removes the selected resource and compares the full list of diagnostic codes, files, lines and references. The copied upstream projects are temporary and are omitted from this release.

| Project | Removed resource | Expected missing references |
| --- | --- | --- |
| 2D platformer | gui/pause_menu_singleplayer.tscn | 1 |
| 3D kinematic character | models/cube.mesh | 3 |
| 2D physics platformer | player/bullet.png | 4 |

Each unmodified project must exit 0. Each mutation must exit 1. These controlled failures exercise actual project references at the pinned commit. The baseline projects pass and the deletions are created for this test.

## Local compatibility trial

Control Gallery at the same pinned upstream revision adds a UI project with
three scanned source files and five references. The working tree must match
the pinned revision for each selected project. Run the corpus command after
adding gui/control_gallery to the sparse checkout. This trial uses public
source code locally. It represents no participation by the upstream owner.

For a repeatable local trial, add --with-provenance to the corpus command
and retain the report. It identifies each pinned commit and project directory.
This trial includes the unmodified Godot demos and the isolated resource-removal
variants. Upstream maintainers were not asked to review or endorse the trial.
