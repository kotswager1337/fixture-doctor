# Public Godot regression corpus

Install the wheel before running this check. Set up a fresh checkout with Git:

```powershell
New-Item -ItemType Directory corpus/compact -Force
git -C corpus/compact init
git -C corpus/compact remote add origin https://github.com/godotengine/godot-demo-projects.git
git -C corpus/compact config remote.origin.promisor true
git -C corpus/compact config remote.origin.partialclonefilter blob:none
git -C corpus/compact fetch --filter=blob:none --depth=1 origin 64e8cd6dd1495acf1dfa1461d632b9b18abeab0e
git -C corpus/compact sparse-checkout set 2d/platformer 3d/kinematic_character 2d/physics_platformer
git -C corpus/compact -c filter.lfs.smudge= -c filter.lfs.required=false checkout --detach FETCH_HEAD
python examples/run_public_corpus.py corpus
```

The pinned [upstream Godot demos](https://github.com/godotengine/godot-demo-projects/tree/64e8cd6dd1495acf1dfa1461d632b9b18abeab0e) include a scene-heavy 2D platformer (30 files, 72 references), a 3D character demo (8 files, 14 references), and a physics platformer (16 files, 41 references). The static rules reported no problems in this run. These observations cover the scanner's current scope. The corpus uses file presence and does not check the materialized contents of Git LFS assets or execute Godot.

For reproducible negative cases, run `python examples/release_demos.py`. These first-party fixtures remove an ignored texture from a fresh clone and remove an asset referenced by an unchanged scene on a test PR. The upstream check produced no confirmed defects to reproduce.

To reproduce the published counts exactly, use the v0.29.0 wheel. Newer analyzer versions cover additional formats and can be compared using --observe.
