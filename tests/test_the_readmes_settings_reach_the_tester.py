"""The settings that the README shows for an Ivy tester are read where it puts them.

PANTHER ignores a setting that stands in the wrong place, with a warning only, so
an example with a wrong layout looks as if it worked. Each example of the README's
configuration and build-mode chapters is loaded here as a part of a user's file,
and each name in its table of settings must be one that the tester has.
"""

import re
from pathlib import Path

import pytest
import yaml
from panther.config import ConfigurationManager

from ..config_schema import PantherIvyConfig

pytestmark = pytest.mark.unit

README = (Path(__file__).resolve().parents[1] / "README.md").read_text()
CHAPTERS = {
    title: README.split(f"\n## {title}\n")[1].split("\n## ")[0]
    for title in ("Configuration Options", "Build Modes")
}
EXAMPLES = [
    pytest.param(yaml.safe_load(block), id=f"{title} {place}")
    for title, chapter in CHAPTERS.items()
    for place, block in enumerate(re.findall(r"```yaml\n(.*?)```", chapter, re.S))
]
SERVER = {
    "implementation": {"name": "picoquic", "type": "iut"},
    "protocol": {"name": "quic", "version": "rfc9000", "role": "server"},
}
# What the examples that show one setting leave out
TESTER = {
    "implementation": {"name": "panther_ivy", "type": "testers"},
    "protocol": {"name": "quic", "role": "client", "target": "picoquic_server"},
}


def test_the_chapters_have_their_examples():
    assert len(EXAMPLES) == 5


@pytest.mark.parametrize("example", EXAMPLES)
def test_each_setting_of_an_example_is_read(example, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("DOCKER_HOST", "unix:///nonexistent-panther-test.sock")
    unknown = []
    monkeypatch.setattr(
        PantherIvyConfig,
        "check_extra_fields",
        classmethod(lambda cls, data, **_: unknown.extend(set(data) - known) or []),
    )
    known = {*PantherIvyConfig.model_fields, "name"}
    [(name, shown)] = example["services"].items()
    services = {name: {**TESTER, **shown}, "picoquic_server": SERVER}
    environment = {"type": "docker_compose"}
    test = {"name": "t", "network_environment": environment, "services": services}
    file = tmp_path / "experiment.yaml"
    file.write_text(yaml.safe_dump({"tests": [test]}))

    _, experiment = ConfigurationManager().load_full_config(str(file))
    service = experiment.tests[0].services[name]

    assert unknown == []
    assert isinstance(service, PantherIvyConfig)
    plain = set(shown) - {"implementation", "protocol", "version"}
    assert {key: getattr(service, key) for key in plain} == {
        key: shown[key] for key in plain
    }


def test_the_table_names_settings_that_the_tester_has():
    names = re.findall(r"^\| `([^`]+)` \|", CHAPTERS["Configuration Options"], re.M)

    assert {"name", "test", "timeout"} <= set(names)
    assert set(names) <= {*PantherIvyConfig.model_fields, "name"}
