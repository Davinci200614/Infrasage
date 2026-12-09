"""Open-world evidence: an impossible outcome re-opens an unmodelled cause."""

from __future__ import annotations

import pytest

from backend.core.models import Decision, DiagnosticTest
from backend.core.orchestrator import StoppingConfig, stopping_decision
from backend.diagnosis.bayesian import bayesian_update

OPEN = ('other',)
INITIAL = {'named': 0.9, 'other': 0.1}


def _test() -> DiagnosticTest:
    return DiagnosticTest(
        'probe', ('normal', 'frozen'),
        {'named': {'normal': 0.999999, 'frozen': 1e-6},
         'other': {'normal': 0.2, 'frozen': 0.8}},
        1.0, 1.0)


def test_a_healthy_outcome_reserves_no_mass_for_the_open_world():
    prior = {'named': 0.5, 'other': 0.5}
    opened = bayesian_update(prior, _test(), 'normal', open_world=OPEN)
    closed = bayesian_update(prior, _test(), 'normal')
    assert opened == pytest.approx(closed)
    assert opened['other'] < 0.3


def test_healthy_outcomes_still_punish_the_open_world_cause():
    beliefs = dict(INITIAL)
    for _ in range(17):
        beliefs = bayesian_update(beliefs, _test(), 'normal', open_world=OPEN)
    assert beliefs['other'] < 1e-9


def test_an_impossible_outcome_reopens_the_open_world_cause():
    beliefs = dict(INITIAL)
    for _ in range(17):
        beliefs = bayesian_update(beliefs, _test(), 'normal', open_world=OPEN)
    beliefs = bayesian_update(beliefs, _test(), 'frozen', open_world=OPEN,
                              open_world_prior=INITIAL)
    assert beliefs['other'] > 0.5
    assert max(beliefs, key=beliefs.get) == 'other'


def test_open_world_dominates_from_an_even_prior():
    prior = {'named': 0.5, 'other': 0.5}
    posterior = bayesian_update(prior, _test(), 'frozen', open_world=OPEN)
    assert posterior['other'] > 0.99


def test_open_world_leader_abstains_instead_of_diagnosing_healthy():
    config = StoppingConfig(confidence_threshold=0.8, unknown_hypotheses=OPEN)
    decision, reason = stopping_decision({'named': 0.01, 'other': 0.99}, [], 1, 1, 0, config)
    assert decision == Decision.ABSTAIN
    assert 'other' in reason


def test_named_leader_still_diagnoses():
    config = StoppingConfig(confidence_threshold=0.8, unknown_hypotheses=OPEN)
    decision, _ = stopping_decision({'named': 0.9, 'other': 0.1}, [], 1, 1, 0, config)
    assert decision == Decision.DIAGNOSED


def test_open_world_update_properties_on_random_models():
    import math
    import random
    from backend.diagnosis.bayesian import OPEN_WORLD_THRESHOLD

    rng = random.Random(20261209)
    for _ in range(300):
        names = [f'h{i}' for i in range(rng.randint(2, 6))] + ['other']
        outcomes = ('normal', 'odd')

        def row():
            odd = rng.choice([rng.uniform(1e-6, 1e-3), rng.uniform(0.0, 0.5)])
            return {'normal': 1 - odd, 'odd': odd}
        likelihoods = {name: row() for name in names}
        weights = [rng.uniform(0.01, 1) for _ in names]
        prior = {name: w / sum(weights) for name, w in zip(names, weights)}
        test = DiagnosticTest('probe', outcomes, likelihoods, 1.0, 1.0)
        named = [n for n in names if n != 'other']
        for outcome in outcomes:
            posterior = bayesian_update(prior, test, outcome, open_world=('other',), open_world_prior=prior)
            assert math.isclose(sum(posterior.values()), 1.0, rel_tol=1e-9)
            closed = bayesian_update(prior, test, outcome)
            marginal = sum(prior[n] * likelihoods[n][outcome] for n in named) / sum(prior[n] for n in named)
            if marginal >= OPEN_WORLD_THRESHOLD:
                # No re-open: the open-world rule changes nothing.
                assert posterior == pytest.approx(closed)
