from pathlib import Path
import shutil
from fixture_doctor.cli import main

def test_upgrade_3(tmp_path, capsys):
    project = tmp_path / "project"
    shutil.copytree(Path(__file__).resolve().parents[1] / 'examples/pass', project)
    flags = ['--fail-on-scope']

    (project / "scope.tscn").write_text('[ext_resource type="PackedScene" uid="uid://only" id="3"]', encoding="utf-8")

    code = main(["check", str(project), *flags])
    assert code == 1
    text = capsys.readouterr().out
    assert 'FAIL' in text
