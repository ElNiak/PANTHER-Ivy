"""An Ivy tester's timeout is from one second to one day, as for every service.

The command `timeout 0` sets no limit at all, and `timeout -5` starts nothing, so
a file that asks for either is refused when it is loaded, before anything is built.
"""

import pytest
import yaml
from panther.config import ConfigurationManager
from panther.config.core.models.service import ServiceConfig

from ..config_schema import PantherIvyConfig

pytestmark = pytest.mark.unit


@pytest.fixture
def load(tmp_path, monkeypatch):
    """Load a file whose tester has the timeout, in the service or its section."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("DOCKER_HOST", "unix:///nonexistent-panther-test.sock")

    def load_with(timeout, place="service"):
        protocol = {"name": "minip", "version": "functional"}
        tester = {
            "implementation": {"name": "panther_ivy", "type": "testers"},
            "protocol": {**protocol, "role": "server"},
            "test": "ping_client_test",
        }
        section = tester if place == "service" else tester[place]
        section["timeout"] = timeout
        client = {
            "implementation": {"name": "ping_pong", "type": "iut"},
            "protocol": {**protocol, "role": "client", "target": "tester"},
        }
        test = {
            "name": "pings",
            "network_environment": {"type": "docker_compose"},
            "services": {"tester": tester, "client": client},
        }
        file = tmp_path / "experiment.yaml"
        file.write_text(yaml.safe_dump({"tests": [test]}))
        _, experiment = ConfigurationManager().load_full_config(str(file))
        return experiment.tests[0].services["tester"]

    return load_with


@pytest.mark.parametrize("place", ["service", "implementation"])
@pytest.mark.parametrize(
    ("timeout", "limit"),
    [
        (0, "greater than or equal to 1"),
        (-5, "greater than or equal to 1"),
        ("0", "greater than or equal to 1"),
        (86401, "less than or equal to 86400"),
    ],
)
def test_a_timeout_beyond_the_limits_is_refused_by_name(load, timeout, limit, place):
    with pytest.raises(ValueError) as refused:
        load(timeout, place)

    text = str(refused.value)
    assert "Test 'pings': service 'tester'" in text
    assert "\ntimeout\n" in text
    assert limit in text


@pytest.mark.parametrize("timeout", [1, 86400])
def test_the_limits_themselves_are_taken(load, timeout):
    tester = load(timeout)

    assert isinstance(tester, PantherIvyConfig)
    assert tester.timeout == timeout


def test_the_limits_are_those_of_every_service():
    """The tester has a timeout field of its own, for its default and its text."""
    ours, every = (
        model.model_fields["timeout"].metadata
        for model in (PantherIvyConfig, ServiceConfig)
    )
    assert ours == every != []
