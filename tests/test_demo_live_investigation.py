"""The demo launcher can keep a record of the investigation it prints."""
import json

from scripts import demo_live_investigation as demo

PAYLOAD = {'decision': 'HEALTHY', 'diagnosed_hypothesis': 'no_fault', 'investigation': {'trace': []}}
ARGS = ['--redis-id', 'r', '--worker-id', 'w', '--runtime-only']


def test_report_is_saved_and_printed(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(demo, 'run_live_investigation_payload', lambda args: dict(PAYLOAD))

    assert demo.main([*ARGS, '--report-dir', str(tmp_path)]) == 0

    printed = json.loads(capsys.readouterr().out)
    files = list(tmp_path.glob('investigation-*.json'))
    assert len(files) == 1
    saved = json.loads(files[0].read_text())
    assert saved == printed
    assert saved['artifact_path'] == str(files[0])
    assert saved['decision'] == 'HEALTHY'


def test_report_is_not_saved_by_default(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(demo, 'run_live_investigation_payload', lambda args: dict(PAYLOAD))
    monkeypatch.setattr(demo, 'DEFAULT_REPORT_DIR', tmp_path)

    assert demo.main(ARGS) == 0

    assert 'artifact_path' not in json.loads(capsys.readouterr().out)
    assert not list(tmp_path.iterdir())


def test_report_dir_is_not_passed_to_the_investigation_parser(tmp_path):
    args = demo.parse_args([*ARGS, '--report-dir', str(tmp_path)])
    assert args.runtime_only is True
    assert not hasattr(args, 'report_dir')
