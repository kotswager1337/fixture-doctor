from pathlib import Path
import shutil
from fixture_doctor.cli import main

def test_upgrade_4(tmp_path, capsys):
    project = tmp_path / "project"
    shutil.copytree(Path(__file__).resolve().parents[1] / 'examples/fail', project)
    flags = ['--format', 'github', '--annotations-limit', '0']

    code = main(["check", str(project), *flags])
    assert code == 1
    text = capsys.readouterr().out
    assert 'omitted' in text
