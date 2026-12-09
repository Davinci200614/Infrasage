"""The demo launcher must keep a record of the investigation it prints."""
import json

from backend.api.investigate import InvestigationResult, TestResult as DiagnosticTestResult
from scripts import demo_live_investigation as demo


def test_report_is_saved_and_printed(tmp_path, monkeypatch, capsys):
    class Loaded:
        metadata = {'model': {'model_id': 'm', 'version': '1', 'status': 'research'}}

    class Manager:
        def close(self):
            pass

    result = InvestigationResult(
        decision='ABSTAIN',
        abstained=True,
        posterior={'a': 0.5},
        tests=[DiagnosticTestResult('t', 'running', 'completed', 1)],
        total_tests=1,
        elapsed_seconds=0.1,
    )

    monkeypatch.setattr(demo, 'load_catalogues', lambda **kwargs: Loaded())
    monkeypatch.setattr(demo, 'CollectorManager', lambda loaded: Manager())
    monkeypatch.setattr(demo, 'run_live_investigation', lambda *args: result)
    monkeypatch.setattr(demo, 'OUTPUT_DIR', tmp_path)

    assert demo.main(['--redis-id', 'r', '--worker-id', 'w', '--runtime-only']) == 0

    printed = json.loads(capsys.readouterr().out)
    files = list(tmp_path.glob('investigation-*.json'))
    assert len(files) == 1
    saved = json.loads(files[0].read_text())
    assert saved == printed
    assert saved['artifact_path'] == str(files[0])
    assert saved['investigation']['decision'] == 'ABSTAIN'
