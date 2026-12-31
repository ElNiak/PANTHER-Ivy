import logging
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, ClassVar, Dict, List, Optional, Set

from panther.config.core.models.service import (
    ImplementationConfig,
    ProtocolConfig,
    ServiceConfig,
    VersionBase,
)
from panther.plugins.services.testers.panther_ivy.api.discovery import (
    find_default_version,
)
from pydantic import BaseModel, Field, PrivateAttr, model_validator

from ._shared import replay_seed

logger = logging.getLogger(__name__)

# One folder of version files per protocol: version_configs/<protocol>/<version>.yaml
VERSION_CONFIGS_DIR = Path(__file__).resolve().parent / "version_configs"


class AvailableTests(BaseModel):
    tests: List[Dict[str, str]] = Field(
        default_factory=list, description="List of available tests"
    )

    @staticmethod
    def load_tests_from_directory(tests_dir: str) -> "AvailableTests":
        """Load all Ivy files available from protocol-testing folders."""
        logging.debug("Loading tests from %s", tests_dir)
        tests = []
        for root, _, files in os.walk(tests_dir):
            for file in files:
                if file.endswith(".ivy") and "test" in file:  # TODO
                    test_path = os.path.relpath(root, tests_dir)
                    test_type = os.path.basename(root)
                    tests.append(
                        {
                            "path": test_path,
                            "type": test_type.replace("_tests", ""),  # TODO
                            "name": file,
                            "enabled": False,
                            "description": "",
                        }
                    )
                    logging.debug(
                        "Found test: %s, type: %s, name: %s",
                        test_path,
                        test_type.replace("_tests", ""),
                        file,
                    )
        # Sort tests by name to ensure deterministic order
        tests.sort(key=lambda x: x["name"])
        return AvailableTests(tests=tests)


class Test(BaseModel):
    name: str = Field(..., description="Test name")
    protocol: str = Field(..., description="Protocol name")
    endpoint: str = Field(..., description="Test endpoint")


# Standard environment variables following PANTHER patterns with simplified path
# resolution
DEFAULT_ENVIRONMENT_VARIABLES = {
    "PROTOCOL_TESTED": "",
    "TEST_IMPL": "",
    "IVY_DEBUG": "1",
    "RUST_LOG": "debug",
    "RUST_BACKTRACE": "1",
    "SOURCE_DIR": "/opt/",
    "IVY_DIR": "$SOURCE_DIR/panther_ivy",
    # TODO: This version should be resolved dynamically rather than hardcoded
    "PYTHON_IVY_DIR": (
        "/root/.pyenv/versions/3.10.12/lib/python3.10/site-packages/"
        "panther_ms_ivy-1.10.1-py3.10-linux-x86_64.egg/"
    ),
    "IVY_INCLUDE_PATH": "/opt/panther_ivy/ivy/include/1.7",
    # Z3_LIBRARY_DIRS, Z3_LIBRARY_PATH, and LD_LIBRARY_PATH are intentionally
    # omitted here. They are only needed when z3_source=local and are added
    # conditionally by PantherIvyServiceManager._get_ivy_environment_variables().
    "PROOTPATH": "$SOURCE_DIR",
    "PYTHONPATH": "$PYTHONPATH:/opt/aioquic/src/",
    "ADDITIONAL_PATH": (
        "/root/.pyenv/versions/3.10.12/bin:/go/bin:"
        "/root/.pyenv/plugins/pyenv-virtualenv/shims:/root/.pyenv/shims:"
        "/root/.pyenv/bin:/root/.pyenv/bin:/snap/bin"
    ),
    "ADDITIONAL_PYTHONPATH": (
        "/app/implementations/quic-implementations/aioquic/src/:$PYTHON_IVY_DIR"
    ),
    # Protocol path configuration
    "PANTHER_IVY_BASE_PATH": "$IVY_DIR/protocol-testing",
    "PANTHER_IVY_APT_SUBPATH": "apt/apt_protocols",
    "PANTHER_IVY_STANDARD_SUBPATH": "",
    "PROTOCOL_PATH": "$PANTHER_IVY_BASE_PATH/$PROTOCOL_TESTED",
    # Where a QUIC tester writes the server's session ticket and transport
    # parameter limits, for the early-data test's second connection to read:
    # the run's own output folder, which PANTHER makes before the tester starts.
    # The server's address token stays in the model folder (NEW_TOKEN_FILE),
    # where a test that sends a stored token finds the one that is kept with the
    # model
    "EARLY_DATA_PATH": "/app/logs/artifacts",
    "ZRTT_SSLKEYLOGFILE": "$PROTOCOL_PATH/last_tls_key.txt",
    "RETRY_TOKEN_FILE": "$PROTOCOL_PATH/last_retry_token.txt",
    "NEW_TOKEN_FILE": "$PROTOCOL_PATH/last_new_token.txt",
    "ENCRYPT_TICKET_FILE": "$PROTOCOL_PATH/last_encrypt_session_ticket.txt",
    "SESSION_TICKET_FILE": "$EARLY_DATA_PATH/last_session_ticket_cb.txt",
    "SAVED_PACKET": "$PROTOCOL_PATH/saved_packet.txt",
    "initial_max_stream_id_bidi": "$EARLY_DATA_PATH/initial_max_stream_id_bidi.txt",
    "initial_max_stream_id_uni": "$EARLY_DATA_PATH/initial_max_stream_id_uni.txt",
    "active_connection_id_limit": "$EARLY_DATA_PATH/active_connection_id_limit.txt",
    "initial_max_stream_data_bidi_local": (
        "$EARLY_DATA_PATH/initial_max_stream_data_bidi_local.txt"
    ),
    "initial_max_stream_data_bidi_remote": (
        "$EARLY_DATA_PATH/initial_max_stream_data_bidi_remote.txt"
    ),
    "initial_max_stream_data_uni": "$EARLY_DATA_PATH/initial_max_stream_data_uni.txt",
    "initial_max_data": "$EARLY_DATA_PATH/initial_max_data.txt",
    # Protocol-specific certificate and key paths
    "PANTHER_IVY_CERT_PATH": "$PANTHER_IVY_BASE_PATH/$PROTOCOL_TESTED/leaf_cert.pem",
    "PANTHER_IVY_KEY_PATH": "$PANTHER_IVY_BASE_PATH/$PROTOCOL_TESTED/leaf_cert.key",
    "PANTHER_IVY_TICKET_PATH": (
        "$PANTHER_IVY_BASE_PATH/$PROTOCOL_TESTED/last_session_ticket.txt"
    ),
}

# Direct parameter fields following PANTHER patterns


class PantherIvyVersion(VersionBase):
    """Version information for PantherIvy following PANTHER standards."""

    # Provide defaults for required base fields
    version: str = Field(default="", description="Version string")
    commit: str = Field(default="", description="Git commit hash")
    dependencies: List[Dict[str, str]] = Field(
        default_factory=list, description="List of dependencies"
    )

    # Additional fields beyond VersionBase
    env: Optional[Dict] = Field(
        default_factory=dict, description="Environment variables"
    )
    parameters: Optional[Dict] = Field(default_factory=dict, description="Parameters")
    client: Optional[Dict] = Field(
        default_factory=dict, description="Client configuration"
    )
    server: Optional[Dict] = Field(
        default_factory=dict, description="Server configuration"
    )

    # The protocol folder the version was loaded from by its name, set by
    # PantherIvyConfig.load_version. None for the default version, for one loaded
    # from a folder given by its path and for one built without load_version:
    # these are not checked against the service's protocol
    _protocol_folder: Optional[str] = PrivateAttr(default=None)


def _version_folder(version: Optional[str], protocol_name: Optional[str]) -> Path:
    """Return the folder of ``version_configs/`` to load a version from.

    Args:
        version: The version's name, or None for the protocol's default one.
        protocol_name: The service's protocol, or None when the caller does not
            know it.

    Returns:
        The protocol's own folder, whether or not it exists. With no protocol
        name, QUIC's folder, unless it has no file of that version and another
        protocol's folder has one.
    """
    if protocol_name:
        return VERSION_CONFIGS_DIR / protocol_name.lower()
    quic_dir = VERSION_CONFIGS_DIR / "quic"
    if version and not (quic_dir / f"{version}.yaml").exists():
        for folder in sorted(VERSION_CONFIGS_DIR.iterdir()):
            if (folder / f"{version}.yaml").exists():
                return folder
    return quic_dir


class PantherIvyConfig(ServiceConfig):
    """Panther-Ivy formal verification tester configuration.

    Integration with Microsoft's Ivy formal verification tool for
    specification-based protocol testing. Ivy generates test traffic from
    formal protocol models and verifies implementation compliance.

    Warning:
        Ivy integration requires formal protocol specifications and is
        intended for advanced users familiar with formal verification.
        First build takes ~30 minutes due to Z3 compilation.

    Z3 Build Modes (``z3_source``):
        - **local** -- builds Z3 from submodule (~30 min), full compatibility
        - **pip** -- uses ``pip install z3-solver`` (faster, limited features)

    Compilation Modes (``build_mode``):
        - **(empty)** -- original method, Shadow NS compatible
        - **debug-asan** -- AddressSanitizer (``-O1 -g -fsanitize=address``)
        - **rel-lto** -- Link Time Optimization (``-O3 -flto``)
        - **release-static-pgo** -- PGO + static linking (``-fprofile-use``)

    QUIC version (``iversion``, which the version file sets):
        - **1, 29 and 28** -- version 1, draft 29 and draft 28
        - **34 and 27** -- the model has no key to check a Retry packet of these
          drafts, so the result of a test that meets a Retry says nothing about
          the implementation. No shipped version file sets them

    Random seed (``version: {parameters: {seed: N}}`` in the service):
        - **1 to 2147483647** -- the tester's random draws start from this number
        - **0** (default) -- for QUIC, PANTHER picks a new number for each run and
          logs it, so that it can be set later; for MiniP, 0 is a seed like any
          other; a BGP tester gets no seed and starts from its own default, 1
        - Any other value is passed on as it is, for QUIC with a warning: the
          tester reads what is no number as 0

        A test with ``iterations`` above 1 runs again as a whole, and each replay
        of it gets a seed of its own, for every protocol: replay k gets the
        number that is set plus k - 1, or a new number each time when the seed
        is 0 or not set. The replay's log and its ``test_config.yaml`` hold it.

        A seed repeats the random draws, not the whole run: the timing of the
        packets, the encryption keys and each new compile of the tester differ.
        Under PANTHER's ``iterations`` execution environment, each
        ``seed=<number>`` word of a QUIC test's command counts up by one per
        iteration, from the number that is set or picked.

    Language: C/C++ + Python | Source: panther_ivy submodule
    Build time: ~30 min (first build) | Docker image: ~1GB

    Example YAML::

        services:
          tester:
            implementation:
              name: panther_ivy
              type: testers
            protocol:
              name: quic
              version: rfc9000
              role: server
    """

    VERSION_CLASS: ClassVar[Optional[type]] = PantherIvyVersion

    # Override required fields with plugin-specific defaults
    implementation: ImplementationConfig = Field(
        default_factory=lambda: ImplementationConfig(
            name="panther_ivy", type="testers"
        ),
        description="Implementation configuration",
    )
    protocol: ProtocolConfig = Field(
        default_factory=lambda: ProtocolConfig(name="quic", role="server"),
        description="Protocol configuration",
    )

    # Typed version (loaded from version_configs/)
    version: PantherIvyVersion = Field(
        default_factory=lambda: PantherIvyConfig.load_version(),
        description="Version configuration",
    )

    test: str = Field(
        default="",
        description=(
            "Test name for testers. quic_server_test_0rtt makes two connections. "
            "A pass of it says that the server accepted the early data, finished "
            "the handshake and sent data, and lowered none of the seven "
            "remembered limits (one that it leaves out counts with its default); "
            "it does not say that the server answered the early request"
        ),
    )
    use_system_models: bool = Field(
        default=False, description="Use system models for the test"
    )

    environment: Dict[str, str] = Field(
        default_factory=lambda: DEFAULT_ENVIRONMENT_VARIABLES.copy(),
        description="Environment variables",
    )
    # Direct parameter fields following PANTHER patterns
    tests_output_dir: str = Field(
        default="temp/", description="Directory where the tests output will be stored"
    )
    tests_build_dir: str = Field(
        default="build/", description="Directory where the tests will be built"
    )
    internal_iterations_per_test: int = Field(
        default=300,
        description=(
            "Number of internal iterations per test when running the solver loop"
        ),
    )
    timeout: int = Field(
        default=120,
        ge=1,
        le=86400,
        description=(
            "Timeout for each test (in seconds). It covers both connections of "
            "the QUIC model's early-data test, quic_server_test_0rtt, whose "
            "result says which one was running when the limit ended the run, "
            "unless the second one had already printed its result."
        ),
    )
    keep_alive: bool = Field(
        default=False, description="Keep the Ivy process alive after the tests"
    )
    run_in_docker: bool = Field(
        default=True, description="Run the tests in a Docker container"
    )
    get_tests_stats: bool = Field(
        default=True, description="Get the statistics of the tests"
    )
    build_mode: Optional[str] = Field(
        default=None,
        description=(
            "Build mode for compilation: '' (original/Shadow compatible), "
            "'debug-asan', 'rel-lto', or 'release-static-pgo'"
        ),
        pattern=r"^(|debug-asan|rel-lto|release-static-pgo)$",
    )
    z3_source: Optional[str] = Field(
        default="local",
        description=(
            "Z3 source: 'local' builds from submodule (~30 min), 'pip' uses pip "
            "z3-solver only (faster)"
        ),
        pattern=r"^(local|pip)$",
    )
    log_level_events: str = Field(
        default="DEBUG",
        description="Log level for Ivy events [Present (DEBUG) or Not Present (INFO)]",
    )
    log_level_binary: str = Field(
        default="DEBUG",
        description=(
            "Log level for Ivy binary (-g, -fsanitize=address) [Present (DEBUG) or "
            "Not Present (INFO)]"
        ),
    )
    optimization_level: str = Field(
        default=None,
        description=(
            "Optimization level for the Ivy binary (O0, O1, O2, O3) - O0 "
            "recommended for debugging"
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def refuse_the_version_of_another_protocol(cls, data: Any) -> Any:
        """Keep a loaded version only when it is from the service's own protocol.

        PANTHER's service builder loads the version from the folder of the
        service's protocol. A config made without the builder, or whose protocol
        is assigned later, can hold another protocol's file. Such a version is
        loaded again from the folder of the service's protocol; when that folder
        has no such file, a WARNING says so and the service gets the default
        version. Assigning a field runs this again on the config's values, so a
        version that was replaced once must pass the next time.

        Args:
            data: The values the config is built from.

        Returns:
            The values, with another protocol's version replaced.
        """
        if not isinstance(data, dict):
            return data
        folder = getattr(data.get("version"), "_protocol_folder", None)
        protocol = data.get("protocol")
        if isinstance(protocol, Mapping):
            name, wanted = protocol.get("name"), protocol.get("version")
        else:
            name = getattr(protocol, "name", None)
            wanted = getattr(protocol, "version", None)
        if folder is None or not isinstance(name, str) or not wanted:
            return data
        if folder == name.lower():
            return data

        try:
            version = cls.load_version(
                protocol_version_override=wanted, protocol_name=name
            )
        except FileNotFoundError as e:
            logger.warning("Could not load version for panther_ivy: %s", e)
            version = cls.load_version()
        return {**data, "version": version}

    @classmethod
    def check_extra_fields(
        cls,
        data: Dict[str, Any],
        context_label: str = "",
        exclude: Optional[Set[str]] = None,
    ) -> List[str]:
        """Warn of undeclared settings, and say what replaces a removed one.

        Args:
            data: The service's settings, as written.
            context_label: The service, for the warnings.
            exclude: Settings that are not checked.

        Returns:
            The names of the undeclared settings.
        """
        removed = {"iterations_per_test"} & (set(data) - (exclude or set()))
        for name in removed:
            logger.warning(
                "%s: %s has no effect, an Ivy tester runs its test once. To run "
                "the whole test several times, set iterations beside the test's "
                "name: each run then has services, a seed and a result of its own",
                context_label or cls.__name__,
                name,
            )
        return sorted(removed) + super().check_extra_fields(
            data, context_label, (exclude or set()) | removed
        )

    def prepare_replay(self, number: int) -> None:
        """Give this service, a copy for one replay of its test, its own seed.

        ``replay_seed`` says which. It is written where the tester's command
        reads the seed, so the configuration saved for the replay repeats it.

        Args:
            number: The replay's number, from 1.
        """
        named = self.protocol.version
        version = self.version
        if named and version.version != named:
            # A configuration made without PANTHER's service builder
            version = self.load_version(
                protocol_version_override=named, protocol_name=self.protocol.name
            )
        settings = self.implementation.version_config
        if not settings or (named and settings.get("version") != named):
            # The run takes these settings alone, so they are the whole version
            settings = {k: v for k, v in version.model_dump().items() if v}

        place = str(getattr(self.protocol.role, "value", self.protocol.role))
        block = settings.get(place)
        # As for the command: a seed in the role's block goes first
        if not isinstance(block, dict) or "seed" not in block:
            place, block = "parameters", settings.get("parameters") or {}
        seed = block.get("seed")
        if place == "parameters" and isinstance(seed, dict) and "value" in seed:
            seed = {**seed, "value": replay_seed(seed["value"], number)}
        else:
            seed = replay_seed(seed, number)
        block = {**block, "seed": seed}
        self.implementation.version_config = {**settings, place: block}
        self.version = version.model_copy(update={place: dict(block)})

    @classmethod
    def load_version(
        cls,
        version_configs_dir: Optional[str] = None,
        version: Optional[str] = None,
        protocol_version_override: Optional[str] = None,
        protocol_name: Optional[str] = None,
    ) -> PantherIvyVersion:
        """Load a version file from its protocol's folder of ``version_configs/``.

        Args:
            version_configs_dir: Folder to load from instead.
            version: Specific version to load (e.g. ``'rfc9000'``).
            protocol_version_override: Protocol version from experiment config,
                used before ``version``.
            protocol_name: The service's protocol: only its folder is read, and
                no version name means that protocol's default version, which
                ``find_default_version`` picks. Without it, a version is looked
                up in QUIC's folder first and then in the other protocols'
                folders, and no version name means QUIC's default version.

        Returns:
            The version.

        Raises:
            FileNotFoundError: When the named version has no file there.
        """
        if version_configs_dir is not None:
            return super().load_version(
                version_configs_dir, version, protocol_version_override
            )
        named = protocol_version_override or version
        folder = _version_folder(named, protocol_name)
        if not named:
            version = find_default_version(folder.name, folder.parent)
        loaded = super().load_version(str(folder), version, protocol_version_override)
        if named:
            loaded._protocol_folder = folder.name
        return loaded
