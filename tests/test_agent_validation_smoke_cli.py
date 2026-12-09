"""The live smoke script refuses to touch the lab without the explicit flag."""
from scripts import agent_validation_smoke


def test_smoke_requires_the_fault_injection_flag(monkeypatch, capsys):
    monkeypatch.setattr(agent_validation_smoke.docker, 'from_env',
                        lambda **kwargs: (_ for _ in ()).throw(AssertionError('Docker must not be touched')))
    assert agent_validation_smoke.main([]) == 2
    assert 'allow-fault-injection' in capsys.readouterr().err


def test_smoke_refuses_when_a_sandbox_already_exists(monkeypatch, capsys):
    monkeypatch.setattr(agent_validation_smoke, 'existing_projects', lambda: {'infrasage-sbx-old1'})
    monkeypatch.setattr(agent_validation_smoke.docker, 'from_env',
                        lambda **kwargs: (_ for _ in ()).throw(AssertionError('Docker must not be touched')))
    assert agent_validation_smoke.main(['--allow-fault-injection']) == 2
    assert 'sandboxes already exist' in capsys.readouterr().err
