"""Suite-wide isolation from the developer's machine settings."""
import pytest


@pytest.fixture(autouse=True)
def twin_validation_off_unless_a_test_enables_it(tmp_path_factory, monkeypatch):
    """The real .env must not decide whether the sandbox tool exists during tests."""
    from backend.tools import twin_validation
    monkeypatch.setattr(twin_validation, 'ENV_FILE', tmp_path_factory.mktemp('env') / '.env')
    monkeypatch.delenv(twin_validation.SWITCH, raising=False)
