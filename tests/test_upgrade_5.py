from pathlib import Path
import shutil
from fixture_doctor.cli import main

def test_upgrade_5(tmp_path, capsys):
    project = tmp_path / "project"
    shutil.copytree(Path(__file__).resolve().parents[1] / 'examples/fail', project)
    flags = []

    summary = tmp_path / "summary.md"
    flags += ["--markdown-summary", str(summary)]

    code = main(["check", str(project), *flags])
    assert code == 1
    text = summary.read_text(encoding='utf-8')
    assert 'Fixture Doctor summary' in text
