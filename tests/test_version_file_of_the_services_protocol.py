"""An Ivy tester's version file comes from its own protocol's folder.

``version_configs/`` holds one folder of version files per protocol. PANTHER's
service builder asks the tester's config class for a version by its name and its
protocol's. A BGP or MiniP tester that names a version gets that protocol's file,
without a warning. The builder refuses a version name of another protocol, as it
refuses a name no folder has. A tester that names no version gets its protocol's
default version.

The builder merges a ``version:`` block of the service's own over the file it
loads, and the block's values win, except its version name and its commit, which
stay the file's. A config that is made without the builder, or whose protocol is
assigned later, is still checked by the config class: it warns of a version the
protocol does not have and keeps the default one.
"""

import logging
from pathlib import Path

import panther
import pytest
import yaml
from panther.config import ConfigurationManager
from panther.config.core.components.builders import ServiceBuilder
from panther.config.core.models.service import ProtocolConfig
from panther.plugins.services.testers.panther_ivy import config_schema
from panther.plugins.services.testers.panther_ivy.config_schema import (
    PantherIvyConfig,
    PantherIvyVersion,
)

NOT_LOADED = "Could not load version for panther_ivy"
BLOCK = {
    "version": "mine",
    "commit": "written-by-hand",
    "env": {"PROTOCOL_TESTED": "mine", "ADDED": "1"},
}
VERSION_FILES = Path(config_schema.__file__).resolve().parent / "version_configs"
SHIPPED_BGP = (
    Path(panther.__file__)
    .resolve()
    .parents[1]
    .joinpath("experiment-config", "protocols", "bgp")
)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Point HOME at a temporary folder."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


class Recorder(logging.Handler):
    """Keep the message of every record at WARNING or above."""

    def __init__(self):
        """Start with no message."""
        super().__init__(logging.WARNING)
        self.messages = []

    def emit(self, record):
        """Keep the record's message."""
        self.messages.append(record.getMessage())


@pytest.fixture
def not_loaded():
    """Return the messages about a version that could not be loaded, as they come."""
    ConfigurationManager()
    recorder = Recorder()
    recorder.addFilter(lambda record: NOT_LOADED in record.getMessage())
    loggers = [ServiceBuilder().logger, logging.getLogger(config_schema.__name__)]
    for logger in loggers:
        logger.addHandler(recorder)
    yield recorder.messages
    for logger in loggers:
        logger.removeHandler(recorder)


def build_config(protocol, version=None, block=None):
    """Return the tester config that PANTHER's service builder makes.

    The version name goes in the protocol, the block in the service's own fields.
    """
    fields = {"name": protocol, "role": "server"}
    if version is not None:
        fields["version"] = version
    config = ServiceBuilder().build(
        {
            "name": "ivy",
            "implementation": {"name": "panther_ivy", "type": "testers"},
            "protocol": fields,
            **({"version": block} if block else {}),
        }
    )
    assert type(config) is PantherIvyConfig
    return config


def build(protocol, version=None):
    """Return the version of the tester config that the service builder makes."""
    return build_config(protocol, version).version


def in_file(protocol, version):
    """Return what a version file says, merged over the version's defaults."""
    path = VERSION_FILES / protocol / f"{version}.yaml"
    return PantherIvyVersion(**yaml.safe_load(path.read_text())).model_dump()


@pytest.mark.parametrize(
    ("protocol", "version"),
    [
        ("bgp", "rfc4271"),
        ("minip", "functional"),
        ("minip", "random"),
        ("quic", "rfc9000"),
        ("quic", "draft29"),
        ("QUIC", "rfc9000"),
    ],
)
def test_a_tester_gets_its_own_protocols_version_file(protocol, version, not_loaded):
    """The builder's tester holds the file's values, and nothing is warned."""
    assert build(protocol, version).model_dump() == in_file(protocol.lower(), version)
    assert not_loaded == []


@pytest.mark.parametrize(
    ("protocol", "version"),
    [
        ("quic", "rfc4271"),
        ("quic", "functional"),
        ("bgp", "rfc9000"),
        ("bgp", "functional"),
        ("minip", "rfc4271"),
        ("coap", "rfc9000"),
        ("bgp", "rfc4272"),
        ("quic", "rfc9000x"),
    ],
)
def test_a_version_the_protocol_does_not_have_is_refused(protocol, version, not_loaded):
    """The refusal names the version and the protocol, and no warning comes first."""
    with pytest.raises(ValueError) as refused:
        build(protocol, version)

    assert str(refused.value).startswith(
        f"protocol.version {version!r}: panther_ivy has no version file of that name "
        f"for protocol {protocol}; "
    )
    assert not_loaded == []


@pytest.mark.parametrize(
    ("protocol", "default"),
    [("quic", "rfc9000"), ("bgp", "rfc4271"), ("minip", "functional")],
)
def test_a_tester_with_no_version_name_gets_its_protocols_default(
    protocol, default, not_loaded
):
    """The default version is the one the protocol's plugin declares."""
    assert build(protocol).model_dump() == in_file(protocol, default)
    assert not_loaded == []


@pytest.fixture
def shared_name(tmp_path, monkeypatch):
    """Give QUIC and BGP a file of one name, whose commit is the protocol's name."""
    for protocol in ("quic", "bgp"):
        folder = tmp_path / "version_configs" / protocol
        folder.mkdir(parents=True)
        folder.joinpath("v1.yaml").write_text(f"version: v1\ncommit: {protocol}\n")
    # The builder finds the folder beside the class's module, load_version by the
    # constant: both move, as they do when the plugin is installed elsewhere
    monkeypatch.setattr(config_schema, "__file__", str(tmp_path / "config_schema.py"))
    monkeypatch.setattr(
        config_schema, "VERSION_CONFIGS_DIR", tmp_path / "version_configs"
    )
    return "v1"


def test_a_version_name_two_protocols_share_is_read_from_the_services_own(
    shared_name, not_loaded
):
    """The name alone finds QUIC's file first; the BGP tester gets BGP's.

    With a block merged over it, too: the config class does not check that one.
    """
    assert build("bgp", shared_name).commit == "bgp"
    assert build_config("bgp", shared_name, block=BLOCK).version.commit == "bgp"
    assert build("quic", shared_name).commit == "quic"
    assert not_loaded == []


def test_load_version_without_a_protocol_prefers_quics_file(shared_name):
    """Another protocol's folder is read only for a name that QUIC does not have."""
    assert PantherIvyConfig.load_version(version=shared_name).commit == "quic"


def test_load_version_reads_only_the_folder_of_the_protocol_it_is_told():
    """The folder's name is lower-case, which the refusal's path shows.

    A file system that ignores case would find the file in either spelling.
    """
    loaded = PantherIvyConfig.load_version(version="rfc4271", protocol_name="BGP")
    assert loaded.model_dump() == in_file("bgp", "rfc4271")

    with pytest.raises(FileNotFoundError) as refused:
        PantherIvyConfig.load_version(version="rfc9000", protocol_name="BGP")
    assert str(VERSION_FILES / "bgp" / "rfc9000.yaml") in str(refused.value)


@pytest.mark.parametrize(
    ("protocol", "default"),
    [("quic", "rfc9000"), ("QUIC", "rfc9000"), ("bgp", "rfc4271"), ("minip", "fail")],
)
def test_load_version_with_a_protocol_and_no_name_reads_its_default(protocol, default):
    """The protocol's own folder is read, and QUIC's default is not draft 29."""
    loaded = PantherIvyConfig.load_version(protocol_name=protocol)

    assert loaded.model_dump() == in_file(protocol.lower(), default)


def test_a_config_made_without_a_version_holds_quics_default():
    """It is the default that ``panther plugins params panther_ivy`` prints."""
    assert PantherIvyConfig().version.model_dump() == in_file("quic", "rfc9000")


def test_a_folder_without_a_file_gives_an_empty_version(shared_name):
    """MiniP has no folder here: there is no default, and no other protocol's file."""
    loaded = PantherIvyConfig.load_version(protocol_name="minip")

    assert loaded == PantherIvyVersion()


def test_load_version_picks_the_folder_by_the_protocols_version_name():
    """That name is the one that is loaded, so the other must not pick the folder."""
    loaded = PantherIvyConfig.load_version(
        version="rfc4271", protocol_version_override="rfc9000"
    )

    assert loaded.model_dump() == in_file("quic", "rfc9000")


def test_load_version_reads_the_folder_it_is_given(tmp_path):
    """A folder given by its path is read instead of ``version_configs/``."""
    tmp_path.joinpath("rfc9000.yaml").write_text("version: rfc9000\ncommit: given\n")

    loaded = PantherIvyConfig.load_version(str(tmp_path), version="rfc9000")

    assert loaded.commit == "given"


@pytest.mark.parametrize(
    ("protocol", "version", "file"),
    [
        ("quic", "rfc9000", "rfc9000"),
        ("bgp", "rfc4271", "rfc4271"),
        ("minip", "functional", "functional"),
        ("bgp", None, "rfc4271"),
    ],
)
def test_the_builder_merges_the_services_own_block_over_the_version_it_loads(
    protocol, version, file, not_loaded
):
    """The block's values win, except the version name and the commit."""
    config = build_config(protocol, version, block=BLOCK)

    expected = in_file(protocol, file)
    expected["env"] = {**expected["env"], **BLOCK["env"]}
    assert config.version.model_dump() == expected
    assert not_loaded == []


def test_a_block_does_not_stand_in_for_a_missing_version_file():
    """No protocol has a file of that name: the version is refused all the same."""
    with pytest.raises(ValueError, match="has no version file of that name"):
        build_config("bgp", "rfc4272", block=BLOCK)


@pytest.mark.parametrize(
    ("protocol", "version", "block"),
    [
        ("bgp", "rfc4271", None),
        ("bgp", None, None),
        ("bgp", "rfc4271", BLOCK),
        ("quic", "rfc9000", BLOCK),
    ],
)
def test_assigning_a_field_keeps_the_version(protocol, version, block, not_loaded):
    """The version chosen at the build stays, a merged one too, without a warning."""
    config = build_config(protocol, version, block)
    chosen = config.version

    config.timeout = 5
    config.seed = 3

    assert config.timeout == 5
    assert config.version is chosen
    assert not_loaded == []


def test_a_config_without_a_version_keeps_the_default_one(not_loaded):
    """The default is not replaced later, although the protocol names a version."""
    config = PantherIvyConfig(
        protocol=ProtocolConfig(name="bgp", role="server", version="rfc4271")
    )
    config.timeout = 5

    assert config.version == PantherIvyConfig.load_version()
    assert not_loaded == []


def test_a_config_whose_protocol_changes_still_has_a_version(not_loaded):
    """Assigning the protocol refuses the old protocol's version at once.

    There is one warning, and later assignments add none.
    """
    config = build_config("bgp", "rfc4271")

    config.protocol = ProtocolConfig(name="quic", role="server", version="rfc4271")

    assert config.version == PantherIvyConfig.load_version()
    assert len(not_loaded) == 1

    config.timeout = 5
    config.seed = 3

    assert config.version == PantherIvyConfig.load_version()
    assert len(not_loaded) == 1


def test_a_version_object_given_to_the_config_class_is_kept():
    """Only a version that was loaded by its name is checked."""
    config = PantherIvyConfig(
        version=PantherIvyVersion(version="rfc4271", commit="mine"),
        protocol=ProtocolConfig(name="quic", role="server", version="rfc4271"),
    )

    assert config.version.commit == "mine"


def test_a_loaded_version_is_kept_when_the_protocol_names_none(not_loaded):
    """Without a version name there is no file to look for in another folder."""
    config = PantherIvyConfig(
        version=PantherIvyConfig.load_version(version="rfc9000"),
        protocol=ProtocolConfig(name="bgp", role="server"),
    )

    assert config.version.version == "rfc9000"
    assert not_loaded == []


def test_the_shipped_bgp_files_load_without_the_warning(not_loaded):
    """Each Ivy tester of PANTHER's BGP files holds BGP's version."""
    if not SHIPPED_BGP.is_dir():
        pytest.skip("this PANTHER is installed without its experiment-config folder")
    testers = []
    for file in sorted(SHIPPED_BGP.glob("*.yaml")):
        _, experiment = ConfigurationManager().load_full_config(str(file))
        testers += [
            service
            for test in experiment.tests
            for service in test.services.values()
            if service.implementation.name == "panther_ivy"
        ]

    assert testers
    assert not_loaded == []
    assert {tester.version.version for tester in testers} == {"rfc4271"}
