"""The committed calibration manifest must match the bundled model."""
import json
from pathlib import Path

CATALOGUES = Path(__file__).resolve().parents[1] / 'backend' / 'diagnosis' / 'catalogues'


def test_manifest_matches_probabilities():
    model = json.loads((CATALOGUES / 'probabilities.json').read_text())
    manifest = json.loads((CATALOGUES / 'calibration_manifest.json').read_text())
    assert manifest['model_id'] == model['model_id']
    assert manifest['model_version'] == model['version']
    assert manifest['source_dataset'] == model['source_dataset']
    assert manifest['dataset_sha256'] == model['calibration']['dataset_sha256']
    assert manifest['runs'] == model['calibration']['runs']
    assert manifest['scenario_counts'] == model['calibration']['scenario_counts']
