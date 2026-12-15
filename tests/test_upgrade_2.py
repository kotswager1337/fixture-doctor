from pathlib import Path
import shutil
from fixture_doctor.cli import main

def test_upgrade_2(tmp_path, capsys):
    project = tmp_path / "project"
    shutil.copytree(Path(__file__).resolve().parents[1] / 'examples/fail', project)
    flags = ['--group-by-code', '--format', 'json']

    code = main(["check", str(project), *flags])
    assert code == 1
    text = capsys.readouterr().out
    assert '"finding_codes"' in text
