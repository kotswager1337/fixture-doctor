import subprocess
import sys
import tempfile
from pathlib import Path

from clone_demo import TEXTURE, create_demo, git


def main():
    with tempfile.TemporaryDirectory(prefix="fixture-doctor-local-demo-") as directory:
        root = Path(directory)
        missing, _ = create_demo(root)
        git(root, "switch", "--detach", missing)
        target = root / "assets/player.svg"
        target.parent.mkdir(exist_ok=True)
        target.write_text(TEXTURE, encoding="utf-8")
        return subprocess.run(["fixture-doctor", "compare-local", str(root), "--ref", missing],
                              check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
