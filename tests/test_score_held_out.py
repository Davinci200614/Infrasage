"""score_held_out: fixed models scored on held-out traces, nothing fitted or written."""
import json

from scripts import score_held_out
from tests.test_probability_estimator import catalogue, dataset  # noqa: F401  (fixtures)

BUNDLED = score_held_out.DEFAULT_CATALOGUE_DIR / 'probabilities.json'


def test_scores_each_model_on_the_same_traces(dataset, capsys):  # noqa: F811
    assert score_held_out.main(['--input', str(dataset), '--model', f'bundled={BUNDLED}',
                                '--model', f'again={BUNDLED}']) == 0
    out = capsys.readouterr().out
    assert '18 held-out runs' in out and '| Metric | bundled | again |' in out
    report = score_held_out.score(dataset, [('bundled', BUNDLED)])
    assert report['_input']['runs'] == 18
    assert report['bundled']['summary']['Held-out runs'] == 18
    assert report['bundled']['model']['status'] == json.loads(BUNDLED.read_text())['status']


def test_bad_arguments_and_inputs(tmp_path, capsys):
    import pytest
    with pytest.raises(SystemExit):
        score_held_out.main(['--input', str(tmp_path), '--model', 'no-equals-sign'])
    assert score_held_out.main(['--input', str(tmp_path), '--model', f'bundled={BUNDLED}']) == 1
    assert 'no experiment JSON files' in capsys.readouterr().err
