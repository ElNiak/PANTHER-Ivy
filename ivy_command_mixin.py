"""
Command generation mixin for PantherIvy service manager.

This mixin extracts command generation logic from the IvyCommandGenerator component
to follow standard PANTHER architecture patterns.
"""

import logging
import os
import re
from typing import Any, Dict, List, Optional, Union

from panther.core.command_processor import (
    masked_command_text,
    masked_commands,
    masked_output,
)
from panther.core.command_processor.builders import ServiceCommandBuilder
from panther.core.command_processor.models.shell_command import ShellCommand
from panther.core.command_processor.utils import CommandUtils

from ._shared import (
    classify_endpoint_type,
    is_unset_seed,
    oppose_role,
    pick_seed,
    seed_warning,
)

# A QUIC test that needs an earlier connection to the same server, and the test
# that makes it. One run compiles both, and the script runs them in order.
FIRST_CONNECTION_TESTS = {
    "quic_server_test_0rtt": "quic_server_test_0rtt_stream",
}
CONNECTION_PAIR_SCRIPT = "run_early_data_pair.sh"
# The second connection takes the value of each one's <name>_2 parameter.
SECOND_CONNECTION_PARAMETERS = (
    "the_cid",
    "server_cid",
    "client_port",
    "client_port_alt",
)

# A phase's commands after processing: the command builder's dicts, each with
# "command" and "metadata", or, when the builder cannot be used, their texts.
ProcessedCommands = Union[List[Dict[str, Any]], List[str]]


def _is_critical(phase: str, command: str) -> bool:
    """Say whether a failure of the command ends the phase.

    Args:
        phase: The phase's name, such as "compile" or "pre-compile".
        command: The command's text, which is not blank.

    Returns:
        True in a compile or pre-compile phase, but for a command whose first
        word is ls or echo.
    """
    return "compile" in phase and command.split(maxsplit=1)[0] not in ("ls", "echo")


class IvyCommandMixin:
    """
    Mixin for Ivy-specific command generation.

    This mixin consolidates all command generation logic from the IvyCommandGenerator
    component into methods that can be directly used by the service manager.
    """

    # The seed that seed_of_this_run picked. PANTHER makes one manager per
    # service and run, and every command that it renders gets the same number.
    _picked_seed: Optional[int] = None
    # Whether seed_of_this_run has said what it says of a seed that is set
    _seed_told: bool = False

    def __init__(self, *args, **kwargs):
        """Initialize IvyCommandMixin with ServiceCommandBuilder integration."""
        super().__init__(*args, **kwargs)
        self.command_builder = None
        self._initialize_command_builder()

    def _initialize_command_builder(self):
        """Initialize ServiceCommandBuilder if role is available."""
        if not self.command_builder and hasattr(self, "role"):
            role = getattr(self, "role", None)
            if role:
                self.command_builder = ServiceCommandBuilder(role)
            else:
                self.logger.warning(
                    "No role available for ServiceCommandBuilder initialization"
                ) if hasattr(self, "logger") else None

    def first_connection_test(self) -> Optional[str]:
        """Return the test that makes this test's earlier connection.

        Returns:
            The name of a QUIC test, or None when this service's test makes its
            only connection itself, as every test of a system (APT) model does.
        """
        if self._runs_a_system_model() or self.get_protocol_name() != "quic":
            return None
        return FIRST_CONNECTION_TESTS.get(getattr(self, "test_to_compile", None))

    def _runs_a_system_model(self) -> bool:
        """Say whether the service sets use_system_models, a key of its own level."""
        service_config = getattr(self, "service_config_to_test", None)
        return getattr(service_config, "use_system_models", False) is True

    def tests_to_compile(self) -> List[str]:
        """Return the tests that one run needs, in the order they run.

        Returns:
            The service's test, after the test of its first connection when it
            has one.
        """
        first_test = self.first_connection_test()
        tests = [self.test_to_compile]
        return [first_test, *tests] if first_test else tests

    def seed_of_this_run(self, configured: Any, block: str = "parameters") -> Any:
        """Return the seed that this run's tester gets.

        For a QUIC test, a seed of 0 or none asks for a new number in each run.
        It is picked once and logged once, so that the user can set it later;
        the configuration keeps what the user wrote. A seed that is set is
        returned as it is, with one warning when it is not a whole number that
        the tester can take.

        In a replay of a repeated test, the configuration holds the replay's own
        seed. It is logged once, for a test of any protocol, and so is that
        warning.

        Args:
            configured: The seed that the configuration gives, or None.
            block: The block of the version that a seed counts from: the role's
                when that one holds a seed, else ``parameters``.

        Returns:
            The configured value, or the picked number.
        """
        test_case = getattr(self, "test_case", None)
        replays = getattr(test_case, "replay_count", 1)
        if self.get_protocol_name().lower() != "quic" and replays == 1:
            return configured
        # A command_override runs in place of the command that has the seed
        is_used = self._command_override() is None
        if not is_unset_seed(configured):
            warning = seed_warning(configured)
            if is_used and not self._seed_told:
                self._seed_told = True
                if warning:
                    self.logger.warning("Service '%s': %s", self.service_name, warning)
                elif replays > 1:
                    self.logger.info(
                        "Service '%s' runs %s with the random seed %s in replay %d "
                        "of %d. To run this replay again, use the test_config.yaml "
                        "in its folder, or write in the service's configuration: "
                        "version: {%s: {seed: %s}}",
                        self.service_name,
                        self.test_to_compile,
                        configured,
                        test_case.replay_number,
                        replays,
                        block,
                        configured,
                    )
            return configured
        if self._picked_seed is None:
            self._picked_seed = pick_seed()
            if is_used:
                self.logger.info(
                    "Service '%s' runs %s with the new random seed %d, because its "
                    "seed is 0 or not set. To use this seed again, write in the "
                    "service's configuration: version: {%s: {seed: %d}}",
                    self.service_name,
                    self.test_to_compile,
                    self._picked_seed,
                    block,
                    self._picked_seed,
                )
        return self._picked_seed

    @property
    def seed_counts_up_per_start(self) -> bool:
        """Whether each start of the run command gets the next seed.

        PANTHER's ``iterations`` execution environment starts the command
        several times and reads this attribute. Where it is True, the first
        start gets each ``seed=<number>`` word as it is, and start k that number
        plus k - 1, so the starts draw different values, whether the user set
        the seed or PANTHER picked it.

        Returns:
            True for a QUIC test. A tester of another protocol keeps its seed at
            each start.
        """
        return self.get_protocol_name().lower() == "quic"

    def generate_ivy_pre_compile_commands(self) -> ProcessedCommands:
        """
        Generate pre-compilation commands with IP resolution and environment setup.

        Returns:
            The processed commands
        """
        commands = []

        # Initialize environment file for logging -> use phase-based structure
        commands.append(
            "echo '# Ivy setup log' >>  /app/logs/pre-compile/ivy_setup.log"
        )

        # Network resolution is handled by placeholders
        target_info = ""
        if hasattr(self, "service_targets") and self.service_targets:
            target_info = f" (target: {self.service_targets})"

        commands.append(
            f'echo "Ivy service {self.service_name} using network-aware placeholder '
            f'resolution{target_info}" >> /app/logs/pre-compile/ivy_setup.log'
        )

        # Clean build directory (safe operation - create directory if missing and clean)
        use_system_models = getattr(
            self.service_config_to_test.implementation, "use_system_models", False
        )
        env_protocol_path = self.get_protocol_model_path(use_system_models)
        commands.append(
            f"mkdir -p '{env_protocol_path}/build/' && find "
            f"'{env_protocol_path}/build/' -maxdepth 1 -type f -delete 2>/dev/null || "
            "true"
        )

        return self.phase_command_processed(commands, "pre-compile")

    def generate_ivy_compile_commands(self) -> ProcessedCommands:
        """
        Generate compilation commands including Ivy tool updates and test compilation.

        Returns:
            The processed commands
        """
        commands = []

        try:
            # Emit command generation started event (if available)
            if hasattr(self, "emit_command_generation_started"):
                self.emit_command_generation_started("compile")

            # Build comprehensive compilation commands
            compilation_commands = self._generate_comprehensive_compilation_commands()
            commands.extend(compilation_commands)

            # Notify compilation started (if available)
            if hasattr(self, "notify_service_event"):
                protocol_name = self.get_protocol_name()
                test_to_compile = getattr(self, "test_to_compile", "unknown_test")
                self.notify_service_event(
                    "compilation_started",
                    service_id=self._get_service_id(),
                    service_name=self._get_service_identifier(),
                    details={
                        "protocol": protocol_name,
                        "test": test_to_compile,
                    },
                )

            # Signal ivy compilation completion to coordination system
            service_name = getattr(self, "service_name", "ivy")
            ready_commands = [
                f'echo "Ivy compilation completed for {service_name}" >> '
                "/app/logs/coordination.log",
                f"touch /app/coordination/{service_name}_ivy_ready",
                'echo "ready_$(date +%s)" > '
                f"/app/coordination/{service_name}_ivy_ready",
            ]

            if compilation_commands:
                commands.extend(ready_commands)
            else:
                commands = ready_commands

            # Emit command generated event (if available)
            if hasattr(self, "emit_command_generated"):
                self.emit_command_generated("compile", str(commands))

            return self.phase_command_processed(commands, "compile")
        except Exception as e:
            self.logger.error(
                "Failed to generate compile commands: %s", masked_output(str(e))
            )
            raise

    def generate_ivy_deployment_commands(self, second_connection: bool = False) -> str:
        """
        Generate deployment command arguments for Ivy test execution.

        Args:
            second_connection: Give the ports and connection IDs of a test's
                second connection (the version's ``<name>_2`` parameters).

        Returns:
            str: Command arguments for test execution
        """
        # The configuration and the command are shown with their secrets masked,
        # which is worked out only for a line that is logged
        debug = self.logger.isEnabledFor(logging.DEBUG)
        try:
            self.logger.debug(
                "Generating deployment commands for service: "
                f"{getattr(self, 'service_name', 'unknown')}"
            )

            # Get role from service manager
            role = getattr(self, "role", None)
            if not role:
                self.logger.warning("No role found in service manager")
                raise ValueError("Role is required for deployment command generation")

            # Get service configuration
            service_config = getattr(self, "service_config_to_test", None)
            if not service_config:
                self.logger.warning("No service configuration found")
                raise ValueError(
                    "Service configuration is required for deployment command "
                    "generation"
                )

            # Get role-specific parameters
            params = {}
            role_name = role.name if hasattr(role, "name") else str(role)
            self.logger.debug(f"Role name: {role_name}")

            # First, get parameters from the version config 'parameters' section
            if (
                hasattr(service_config, "implementation")
                and service_config.implementation.version_config
            ):
                version_config = service_config.implementation.version_config
                if debug:
                    self.logger.debug(
                        "Found version_config: %s - %s",
                        type(version_config),
                        masked_command_text(version_config, configuration=True),
                    )

                # version_config is now a dictionary, extract parameters
                if isinstance(version_config, dict) and "parameters" in version_config:
                    version_params = version_config["parameters"]
                    if debug:
                        self.logger.debug(
                            "Extracting version parameters: %s",
                            masked_command_text(version_params, configuration=True),
                        )
                else:
                    self.logger.warning(
                        "No 'parameters' found in version_config: %s",
                        masked_command_text(version_config, configuration=True),
                    )
                    version_params = {}

                if isinstance(version_params, dict):
                    # If it's a dictionary
                    self.logger.debug("Processing version_params as dictionary")
                    for param_name, param_data in version_params.items():
                        if isinstance(param_data, dict) and "value" in param_data:
                            params[param_name] = param_data["value"]
                        else:
                            params[param_name] = param_data
                        if debug:
                            # Masked with its name, which can say that it is a secret
                            data, value = (
                                masked_commands({param_name: shown}, configuration=True)
                                for shown in (param_data, params[param_name])
                            )
                            self.logger.debug(
                                "Processing param %s: %s (type: %s)",
                                param_name,
                                data[param_name],
                                type(param_data),
                            )
                            self.logger.debug(
                                "  -> Set %s = %s", param_name, value[param_name]
                            )
                else:
                    self.logger.warning(
                        "version_params is neither dict nor object with __dict__: "
                        f"{type(version_params)}"
                    )
            else:
                self.logger.warning(
                    "service_config.implementation.version_config not available for "
                    "parameter extraction"
                )

            if hasattr(service_config, "implementation") and hasattr(
                service_config.implementation, "version"
            ):
                implem_version = service_config.implementation.version
                if debug:
                    self.logger.debug(
                        "Version is: %s",
                        masked_command_text(implem_version, configuration=True),
                    )

            # Get role-specific parameters from version_config
            if hasattr(service_config, "implementation") and hasattr(
                service_config.implementation, "version_config"
            ):
                version_config = service_config.implementation.version_config

                if role_name == "server":
                    # Check for server parameters in dict or object
                    server_params = None
                    if isinstance(version_config, dict) and "server" in version_config:
                        server_params = version_config["server"]
                    elif hasattr(version_config, "server"):
                        server_params = version_config.server

                    if server_params:
                        self.logger.debug(
                            "Using server parameters from implementation version"
                        )
                        if debug:
                            self.logger.debug(
                                "Server parameters: %s",
                                masked_command_text(server_params, configuration=True),
                            )
                        if isinstance(server_params, dict):
                            params |= server_params
                        elif hasattr(server_params, "__dict__"):
                            params |= server_params.__dict__
                    else:
                        self.logger.warning(
                            "No server parameters found in implementation version"
                        )
                        raise ValueError("No server parameters found")

                elif role_name == "client":
                    # Check for client parameters in dict or object
                    client_params = None
                    if isinstance(version_config, dict) and "client" in version_config:
                        client_params = version_config["client"]
                    elif hasattr(version_config, "client"):
                        client_params = version_config.client

                    if client_params:
                        self.logger.debug(
                            "Using client parameters from implementation version"
                        )
                        if debug:
                            self.logger.debug(
                                "Client parameters: %s",
                                masked_command_text(client_params, configuration=True),
                            )
                        if isinstance(client_params, dict):
                            params |= client_params
                        elif hasattr(client_params, "__dict__"):
                            params |= client_params.__dict__
                    else:
                        self.logger.warning(
                            "No client parameters found in implementation version"
                        )
                        raise ValueError("No client parameters found")

            # Add additional parameters from implementation
            if hasattr(service_config, "implementation") and hasattr(
                service_config.implementation, "parameters"
            ):
                impl_params = service_config.implementation.parameters
                if hasattr(impl_params, "__dict__"):
                    for param_name, param_obj in impl_params.__dict__.items():
                        if hasattr(param_obj, "value"):
                            params[param_name] = param_obj.value
                        else:
                            params[param_name] = param_obj

            if second_connection:
                for name in SECOND_CONNECTION_PARAMETERS:
                    if params.get(f"{name}_2") is None:
                        raise ValueError(
                            f"{self.test_to_compile} makes a second connection: "
                            f"the version's parameters must give {name}_2"
                        )
                    params[name] = params[f"{name}_2"]

            # Get service name -> this is critical and must not be None
            service_name = getattr(self, "service_name", None)
            if not service_name:
                self.logger.error("Service name is not set in service manager")
                raise ValueError(
                    "Service name is required for network placeholder resolution"
                )

            # Additional validation to ensure it's not None or empty string
            if (
                service_name == "None"
                or service_name == ""
                or not str(service_name).strip()
            ):
                self.logger.error(
                    f"Invalid service name: '{service_name}' -> must be a valid "
                    "service identifier"
                )
                raise ValueError(
                    f"Service name '{service_name}' is invalid for network "
                    "placeholder resolution"
                )

            params["service_name"] = service_name

            # Both connections of a test that makes two get the same seed: it is
            # one setting, and one number in the log repeats both.
            # A seed in the role's block goes before the one in parameters.
            settings = getattr(service_config, "implementation", None)
            version = getattr(settings, "version_config", None)
            role_block = version.get(role_name) if isinstance(version, dict) else None
            holds_seed = isinstance(role_block, dict) and "seed" in role_block
            seed = self.seed_of_this_run(
                params.get("seed"), role_name if holds_seed else "parameters"
            )
            if seed is not None:
                params["seed"] = seed

            # Get target service name
            target = None

            # First check protocol configuration
            if hasattr(service_config, "protocol") and service_config.protocol:
                if debug:
                    self.logger.debug(
                        "Protocol config available: %s",
                        masked_command_text(
                            service_config.protocol, configuration=True
                        ),
                    )
                if hasattr(service_config.protocol, "target"):
                    target = service_config.protocol.target
                    self.logger.info(f"Using target from protocol config: {target}")

            # If no target from protocol, check service_targets
            if not target:
                target = getattr(self, "service_targets", None)
                if target:
                    self.logger.info(f"Using target from service_targets: {target}")

            # Validate target -> for ivy services, we need a target
            if not target:
                if role_name == "client":
                    self.logger.warning(
                        "No target service specified for network resolution"
                    )
                    raise ValueError(
                        "Target service must be specified for Ivy client role"
                    )
                # Fallback to hardcoded defaults
                if role_name == "server":
                    target = "ivy_server"  # Default server service name

            params["target"] = target
            params["role"] = role_name
            params["implementation"] = self.implementation_name
            params["is_server"] = role_name == "server"
            # Ivy role inversion: when testing a server IUT, Ivy acts as client.
            # is_client means "Ivy acts as client in this test", NOT "the IUT is a
            # client".
            params["is_client"] = oppose_role(role_name) == "client"
            params["test_name"] = self.test_to_compile
            params["timeout_cmd"] = f"timeout {service_config.timeout} "

            # Validate critical parameters before template rendering
            critical_params = ["service_name", "target"]
            for param_name in critical_params:
                if param_name not in params:
                    self.logger.error(
                        f"Critical parameter '{param_name}' is missing from template "
                        "params"
                    )
                    raise ValueError(
                        f"Parameter '{param_name}' is required for network "
                        "placeholder resolution"
                    )

                param_value = params[param_name]
                if param_value is None:
                    self.logger.error(
                        f"Critical parameter '{param_name}' is None in template params"
                    )
                    raise ValueError(
                        f"Parameter '{param_name}' cannot be None for network "
                        "placeholder resolution"
                    )

                # Check for string representations of None or empty values
                if str(param_value) in {"None", "", "null", "undefined"}:
                    self.logger.error(
                        f"Critical parameter '{param_name}' has invalid value: "
                        f"'{param_value}'"
                    )
                    raise ValueError(
                        f"Parameter '{param_name}' cannot be '{param_value}' for "
                        "network placeholder resolution"
                    )

            # Use template rendering to generate arguments
            template_name = f"{oppose_role(role_name)}_command.jinja"

            if template_renderer := getattr(self, "template_renderer", None):
                # Preprocess template context to resolve network placeholders
                if hasattr(self, "preprocess_template_context_with_network_resolution"):
                    params = self.preprocess_template_context_with_network_resolution(
                        params
                    )
                    self.logger.debug(
                        "Preprocessed template context with network resolution"
                    )

                cmd_args = template_renderer.render_template(template_name, params)

                # Validate and decode rendered command
                if cmd_args:
                    is_valid, corrected_cmd_args = self._validate_deployment_command(
                        cmd_args
                    )
                    if is_valid:
                        if debug:
                            self.logger.debug(
                                "Generated command args from template: %s",
                                masked_command_text(corrected_cmd_args.strip()),
                            )
                        return corrected_cmd_args.strip()
                    else:
                        self.logger.warning("Command arguments validation failed")
                        raise ValueError("Generated command arguments are invalid")
                else:
                    self.logger.warning("No command arguments generated from template")
                    raise ValueError("Generated command arguments are empty")
            else:
                self.logger.warning("No template renderer available")
                raise ValueError("No template renderer available")

        except Exception as e:
            self.logger.error(
                "Failed to generate deployment commands: %s",
                masked_output(str(e)),
            )
            raise

    def generate_ivy_post_run_commands(self) -> ProcessedCommands:
        """
        Generate post-run cleanup commands.

        Returns:
            The processed commands
        """
        commands = []

        # Copy test binary if needed
        if (
            hasattr(self, "test_to_compile")
            and self.test_to_compile
            and hasattr(self, "env_protocol_model_path")
        ):
            # Get build directory
            tests_build_dir = self._get_build_dir()
            tests = self.tests_to_compile()
            # Every copy comes before the first removal: a removal also takes the
            # tests whose names begin with its own test's name
            for test in tests:
                test_path = os.path.join(
                    self.env_protocol_model_path, tests_build_dir, test
                )
                commands.append(
                    f"cp '{test_path}' '/app/logs/artifacts/{test}'"
                )  # Use phase-based artifacts directory
            for test in tests:
                test_path = os.path.join(
                    self.env_protocol_model_path, tests_build_dir, test
                )
                folder, name = os.path.split(test_path)
                commands.append(
                    f"find '{folder}' -name '{name}*' -type f -delete "
                    "2>/dev/null || true"
                )

        return self.phase_command_processed(commands, "post-run")

    def phase_command_processed(
        self, commands: List[Union[str, ShellCommand]], phase: str
    ) -> ProcessedCommands:
        """
        Process commands for the phase command and log the processed commands.

        This method takes a list of commands and processes them, then logs the
        structured command generation with the provided argument.

        Args:
            commands: The commands to process. A blank one is left out.
            phase: The phase's name. It decides which commands are critical, and
                the log names it.

        Returns:
            One dict per command, or, when the command builder cannot be used,
            the commands' own texts.
        """
        processed_commands = self._process_commands(commands, phase)
        CommandUtils.log_structured_command_generation(
            self.logger, phase, processed_commands
        )
        return processed_commands

    def _build_ivy_update_commands(self) -> List[str]:
        """Build Ivy tool update commands."""
        commands = [
            "echo 'Updating Ivy tool...' >> /app/logs/compile/ivy_setup.log",
            "cd /opt/panther_ivy && sudo env PURE_PYTHON_BUILD=1 python3.10 -m pip "
            "install . >> /app/logs/compile/ivy_setup.log 2>&1",
            "cd /opt/panther_ivy && if [ -f lib/libz3.so ]; then cp lib/libz3.so "
            "/opt/panther_ivy/ivy/z3/ && echo 'Copied libz3.so to ivy/z3/'; else echo "
            "'No local libz3.so (z3_source=pip), skipping copy'; fi >> "
            "/app/logs/compile/ivy_setup.log 2>&1",
            # Ensure target directories exist in the site-packages install
            'mkdir -p "$PYTHON_IVY_DIR/ivy/include/1.7" "$PYTHON_IVY_DIR/ivy/lib" >> '
            "/app/logs/compile/ivy_setup.log 2>&1",
            'echo "Copying updated Ivy files (from /opt/panther_ivy/ivy/include/1.7/) '
            'into $PYTHON_IVY_DIR/ivy/include/1.7/." >> '
            "/app/logs/compile/ivy_setup.log",
            # Initialize copied files list for cleanup tracking
            "echo '' > /app/logs/compile/copied_ivy_files.list",
            "find '/opt/panther_ivy/ivy/include/1.7/' -type f -name '*.ivy' -exec "
            "echo {} ';' >> '/app/logs/compile/copied_ivy_files.list' 2>> "
            "/app/logs/compile/ivy_setup.log",
            "find '/opt/panther_ivy/ivy/include/1.7/' -type f -name '*.ivy' -exec cp "
            "{} \"$PYTHON_IVY_DIR/ivy/include/1.7/\" ';' >> "
            "/app/logs/compile/ivy_setup.log 2>&1",
            # Find and copy files while saving their destinations to the list
            "echo 'Copied files saved to /app/logs/compile/copied_ivy_files.list for "
            "future cleanup' >> /app/logs/compile/ivy_setup.log",
        ]

        # Protocol-specific setup
        if self.get_protocol_name() in ["quic", "apt"]:
            commands.extend(self._build_quic_setup_commands())

        # Set up Ivy model
        commands.extend(self._build_ivy_model_setup_commands())

        return commands

    def _build_quic_setup_commands(self) -> List[str]:
        """Build QUIC-specific setup commands."""
        commands = [
            "echo 'Copying QUIC libraries...' >> /app/logs/compile/ivy_setup.log",
            "cp -f -a '/opt/picotls/'*.a $PYTHON_IVY_DIR/ivy/lib/ >> "
            "/app/logs/compile/ivy_setup.log 2>&1",
            "cp -f -a '/opt/picotls/'*.a '/opt/panther_ivy/ivy/lib/'  >> "
            "/app/logs/compile/ivy_setup.log 2>&1",
            "cp -f '/opt/picotls/include/picotls.h' "
            "$PYTHON_IVY_DIR/ivy/include/picotls.h >> /app/logs/compile/ivy_setup.log "
            "2>&1",
            "cp -f '/opt/picotls/include/picotls.h' "
            "'/opt/panther_ivy/ivy/include/picotls.h' >> "
            "/app/logs/compile/ivy_setup.log 2>&1",
            "cp -r -f '/opt/picotls/include/picotls/.' "
            "$PYTHON_IVY_DIR/ivy/include/picotls >> /app/logs/compile/ivy_setup.log "
            "2>&1",
        ]

        if hasattr(self, "env_protocol_model_path"):
            # Add quic_ser_deser.h copy
            use_system_models = getattr(
                self.service_config_to_test.implementation, "use_system_models", False
            )
            if use_system_models:
                quic_ser_deser_path = (
                    f"{self.env_protocol_model_path}/apt_protocols/quic/quic_utils/"
                    "quic_ser_deser.h"
                )
            else:
                quic_ser_deser_path = (
                    f"{self.env_protocol_model_path}/quic_utils/quic_ser_deser.h"
                )

            commands.append(
                f"cp -f '{quic_ser_deser_path}' $PYTHON_IVY_DIR/ivy/include/1.7/ >> "
                "/app/logs/compile/ivy_setup.log 2>&1"
            )

        return commands

    def _build_ivy_model_setup_commands(self) -> List[str]:
        """Build Ivy model setup commands with endpoint-type-aware file assembly.

        Copies all non-test subdirectories (always needed), then copies only the
        relevant test subdirectory based on the endpoint type derived from the
        current test name and role.  When the expected subdirectory exists, the
        copied files are a strict subset of the previous flat-copy approach.
        When it does not exist, falls back to copying all test files (identical
        to the old approach) and logs a WARNING inside the container.
        """
        if not hasattr(self, "env_protocol_model_path"):
            self.logger.warning(
                "env_protocol_model_path is not set — skipping Ivy model setup commands"
            )
            return []

        model_path = self.env_protocol_model_path
        protocol_name = self.get_protocol_name()
        tests_dir = f"{protocol_name}_tests"
        tests_path = f"{model_path}/{tests_dir}"

        # Determine endpoint type for selective test-directory copy
        role = getattr(self, "role", None)
        role_name = (
            role.name if hasattr(role, "name") else str(role) if role else "server"
        )
        test_name = getattr(self, "test_to_compile", "")
        endpoint_type = classify_endpoint_type(test_name, role_name)
        # Log when no keyword matched and inference was used
        _parts = test_name.lower().split("_")
        _pre_test = _parts[: _parts.index("test")] if "test" in _parts else _parts
        if not {"mim", "client", "server", "attacker"}.intersection(_pre_test):
            self.logger.warning(
                f"No endpoint keyword in test name '{test_name}'; "
                f"inferred '{endpoint_type}' from role '{role_name}'"
            )
        target_test_subdir = f"{endpoint_type}_tests"

        commands = [
            "echo 'Setting up Ivy model (endpoint-type-aware)...' >> "
            "/app/logs/compile/ivy_setup.log",
            f"echo 'Protocol: {protocol_name}, endpoint type: {endpoint_type}, test "
            f"subdir: {target_test_subdir}' >> /app/logs/compile/ivy_setup.log",
            f"echo 'Updating include path from {model_path}' >> "
            "/app/logs/compile/ivy_setup.log",
            # Step 1: Copy all .ivy files OUTSIDE the {protocol}_tests/ directory
            # This covers: {prot}_stack/, {prot}_shims/, {prot}_utils/, etc.
            f"find '{model_path}' -path '{tests_path}' -prune -o -type f -name '*.ivy'"
            f" -exec echo {{}} ';' >> '/app/logs/compile/copied_ivy_files.list' 2>> "
            "/app/logs/compile/ivy_setup.log",
            f"find '{model_path}' -path '{tests_path}' -prune -o -type f -name "
            "'*.ivy' -print"
            f" -exec cp -f {{}} $PYTHON_IVY_DIR/ivy/include/1.7/ ';' >> "
            "/app/logs/compile/ivy_setup.log 2>&1",
            f"echo 'Copied non-test .ivy files from {model_path}' >> "
            "/app/logs/compile/ivy_setup.log",
            # Step 2: Copy only the relevant test subdirectory
            f"if [ -d '{tests_path}/{target_test_subdir}' ]; then "
            f"find '{tests_path}/{target_test_subdir}' -type f -name '*.ivy'"
            f" -exec echo {{}} ';' >> '/app/logs/compile/copied_ivy_files.list' 2>> "
            "/app/logs/compile/ivy_setup.log && "
            f"find '{tests_path}/{target_test_subdir}' -type f -name '*.ivy'"
            f" -exec cp -f {{}} $PYTHON_IVY_DIR/ivy/include/1.7/ ';' >> "
            "/app/logs/compile/ivy_setup.log 2>&1 && "
            f"echo 'Copied test files from {tests_path}/{target_test_subdir}' >> "
            "/app/logs/compile/ivy_setup.log; "
            f"else echo 'WARNING: test subdir {tests_path}/{target_test_subdir} not "
            "found — falling back to full tests copy' >> "
            "/app/logs/compile/ivy_setup.log && "
            f"find '{tests_path}' -type f -name '*.ivy'"
            f" -exec echo {{}} ';' >> '/app/logs/compile/copied_ivy_files.list' 2>> "
            "/app/logs/compile/ivy_setup.log && "
            f"find '{tests_path}' -type f -name '*.ivy'"
            f" -exec cp -f {{}} $PYTHON_IVY_DIR/ivy/include/1.7/ ';' >> "
            "/app/logs/compile/ivy_setup.log 2>&1; "
            f"fi",
            "ls -l $PYTHON_IVY_DIR/ivy/include/1.7/ >> /app/logs/compile/ivy_setup.log",
        ]

        return commands

    def _build_test_compilation_commands(self):
        """
        Build commands for test compilation using ivy_check.

        Returns:
            List[str]: Command sequence for test compilation
        """
        # System (APT) models don't need test compilation
        use_system_models = getattr(
            self.service_config_to_test.implementation, "use_system_models", False
        )
        if use_system_models:
            return []

        container_base_path = self.env_protocol_model_path

        # Get role information
        role = self.role
        role_name = role.name if hasattr(role, "name") else str(role)
        protocol_name = self.get_protocol_name()

        # Get internal iterations from PantherIvyConfig (set via YAML config)
        service_config = getattr(self, "service_config_to_test", None)
        internal_iterations = getattr(
            service_config, "internal_iterations_per_test", 300
        )
        self.logger.debug(
            f"Test compilation config: internal_iterations={internal_iterations}, "
            f"role={role_name}, protocol={protocol_name}"
        )

        # Construct test directory path (use_system_models already returned early)
        test_dir = self._extract_test_directory_from_name(
            self.test_to_compile, role_name
        )
        container_file_path = os.path.join(
            container_base_path, f"{protocol_name}_tests", test_dir
        )

        self.logger.info(f"Container path for test compilation: {container_file_path}")

        # Get build directory
        tests_build_dir = self._get_build_dir()

        commands = []
        tests = self.tests_to_compile()
        for position in range(len(tests)):
            commands += self._build_one_test_compilation(
                tests,
                position,
                container_base_path,
                container_file_path,
                tests_build_dir,
                internal_iterations,
            )
        return commands

    @staticmethod
    def _build_one_test_compilation(
        tests: List[str],
        position: int,
        container_base_path: str,
        container_file_path: str,
        tests_build_dir: str,
        internal_iterations: int,
    ) -> List[str]:
        """Build the commands that compile one test and keep its files.

        The network environment decides how the commands run. Docker Compose
        gives each one a shell of its own and ends the container at the first
        one that fails. The compile's own command therefore writes the status
        file, and ends with the compile's status. Localhost runs them all in
        one shell and goes on after a failure. A later test is therefore left
        out when COMPILE_RESULT is set and not 0, and it passes that status on.

        Args:
            tests: The tests that the run compiles, in order.
            position: Which of them to compile. An earlier one than the last
                writes the status file only when it fails, so that the file
                speaks for all of them.
            container_base_path: The protocol's model folder.
            container_file_path: The folder of the test's source.
            tests_build_dir: The build folder's name in the model folder.
            internal_iterations: The tester's number of cycles (test_iters).

        Returns:
            List[str]: The commands, in order.
        """
        test = tests[position]
        build_dir = f"{container_base_path}/{tests_build_dir}"
        compiled = f"$PYTHON_IVY_DIR/ivy/include/1.7/{test}"
        kept = f"/app/logs/compile/{test}"
        log = ">> /app/logs/compile/ivy_compile.log"
        guard = failed_test = ""
        if position > 0:
            guard = f"(exit ${{COMPILE_RESULT:-0}}) && COMPILED_TEST={test} && "
        if len(tests) > 1:
            failed_test = f": ${{COMPILED_TEST:-{tests[0]}}}"
        failed = f'echo "Compilation failed with code $COMPILE_RESULT{failed_test}"'
        status = f"[ $COMPILE_RESULT -eq 0 ] || {failed}"
        if position == len(tests) - 1:
            succeeded = 'echo "Compilation succeeded"'
            status = f"([ $COMPILE_RESULT -eq 0 ] && {succeeded} || {failed})"
        status += " > /app/logs/compile/compilation_status.txt"
        return [
            f"echo 'Compiling test {test} into "
            f"{container_file_path}/{tests_build_dir}' {log}",
            f"mkdir -p '{build_dir}'",
            f"{guard}cd $PYTHON_IVY_DIR/ivy/include/1.7 && pwd {log} 2>&1 && "
            f"ls -la {log} 2>&1 && echo $PATH && "
            "ivyc show_compiled=false trace=false target=test "
            f"test_iters={internal_iterations} {test}.ivy {log} 2>&1; "
            f"COMPILE_RESULT=$?; {status}; (exit $COMPILE_RESULT)",
            f"echo 'Copying executable from ivy include to build directory...' {log}",
            f"cp {compiled} {build_dir}/ {log} 2>&1",
            f"echo 'Copying executable from ivy include to outputs directory...' {log}",
            f"cp {compiled} {kept} 2>&1",
            f"cp {compiled}.cpp  {kept}.cpp  2>&1",
            f"cp {compiled}.h  {kept}.h  2>&1",
            f"ls -la {build_dir}/ {log}",
        ]

    def _extract_test_directory_from_name(self, test_name: str, role_name: str) -> str:
        """Extract test directory from test name.

        Delegates to classify_endpoint_type() to ensure consistent
        mim/attacker/server/client handling across setup and compilation.
        """
        return f"{classify_endpoint_type(test_name, role_name)}_tests"

    def _get_build_dir(self) -> str:
        """Get build directory from configuration with robust extraction."""
        service_config = getattr(self, "service_config_to_test", None)

        if service_config and hasattr(service_config, "implementation"):
            impl = service_config.implementation

            # Path 1: Direct access to implementation parameters
            if hasattr(impl, "parameters") and impl.parameters:
                params = impl.parameters
                if hasattr(params, "tests_build_dir"):
                    param_value = params.tests_build_dir
                    if hasattr(param_value, "value"):
                        return str(param_value.value)
                    return str(param_value)

            # Path 2: Check version parameters
            if hasattr(impl, "version") and hasattr(impl.version, "parameters"):
                version_params = impl.version.parameters
                if hasattr(version_params, "tests_build_dir"):
                    param_value = version_params.tests_build_dir
                    if hasattr(param_value, "value"):
                        return str(param_value.value)
                    return str(param_value)

            # Path 3: Direct attribute check on implementation
            if hasattr(impl, "tests_build_dir"):
                param_value = impl.tests_build_dir
                if hasattr(param_value, "value"):
                    return str(param_value.value)
                return str(param_value)

        return "build"

    def _generate_comprehensive_compilation_commands(self) -> List[str]:
        """Generate comprehensive compilation commands."""
        self.logger.debug(
            "Generating compilation commands for service: "
            f"{getattr(self, 'service_name', 'unknown')}"
        )

        # Set up environments
        service_config = getattr(self, "service_config_to_test", None)
        if not service_config:
            raise ValueError(
                "service_config_to_test is not set — cannot generate compilation "
                "commands. "
                "Aborting to prevent false 'ready' signal without actual compilation."
            )

        # Get environment configurations
        protocol_env = {}

        if hasattr(service_config, "implementation") and (
            hasattr(service_config.implementation, "version")
            and hasattr(service_config.implementation.version, "env")
        ):
            protocol_env = service_config.implementation.version.env or {}

        # Adjust protocol environment for non-system models
        use_system_models = (
            getattr(service_config.implementation, "use_system_models", False)
            if hasattr(service_config, "implementation")
            else False
        )
        if not use_system_models:
            for key in protocol_env:
                if isinstance(protocol_env[key], str):
                    protocol_env[key] = protocol_env[key].replace(
                        "/apt/apt_protocols", ""
                    )

        # Set test path
        test_to_compile = getattr(self, "test_to_compile", None)
        self.logger.info(f"Setting test path to: {test_to_compile}")

        # Build Ivy tool update commands
        update_commands = self._build_ivy_update_commands()

        # Build test compilation commands
        test_commands = self._build_test_compilation_commands()

        return update_commands + test_commands

    def _process_commands(
        self, commands: List[Union[str, ShellCommand]], phase: str
    ) -> ProcessedCommands:
        """Process commands through ServiceCommandBuilder.

        Args:
            commands: The commands to process. A blank one is left out.
            phase: The phase's name.

        Returns:
            One dict per command, or, when the command builder cannot be used,
            the commands' own texts.
        """

        def raw_commands() -> List[str]:
            """Return each command's text as it was written, without blank ones."""
            texts = (
                (cmd.raw_command if isinstance(cmd, ShellCommand) else cmd).strip()
                for cmd in commands
                if cmd
            )
            return [text for text in texts if text]

        # Ensure command builder is initialized
        if not self.command_builder:
            # Fallback if no command builder available
            return raw_commands()
        try:
            # Reset builder to start fresh
            self.command_builder.reset()

            # Add commands to builder, which refuses a blank one
            for cmd in commands:
                if isinstance(cmd, str) and cmd.strip():
                    self.command_builder.add_command(
                        cmd.strip(),
                        is_critical=_is_critical(phase, cmd),
                    )
                elif isinstance(cmd, ShellCommand) and cmd.command.strip():
                    cmd.metadata.is_critical = _is_critical(phase, cmd.command)

                    # The builder makes a new ShellCommand of the text and of
                    # the fields passed here. It takes no retry_count or tags,
                    # and it detects every other field again from the text, so
                    # what the caller set there is lost (is_shell_builtin,
                    # is_control_structure and the comment's fields too).
                    # is_variable_assignment and is_function_definition have a
                    # parameter, but a True value would stop that detection.
                    meta = cmd.metadata
                    self.command_builder.add_command(
                        cmd.command.strip(),
                        description=meta.description,
                        is_multiline=meta.is_multiline,
                        is_critical=meta.is_critical,
                        is_function_call=meta.is_function_call,
                        is_environment_variable_assignment=(
                            meta.is_environment_variable_assignment
                        ),
                        working_dir=meta.working_directory,
                        environment=dict(meta.environment or {}),
                        timeout=meta.timeout,
                    )

            # Process and return commands
            processed = self.command_builder.process_commands("panther_ivy")

            # Extract command strings from processed format
            # The process_commands returns a list of dicts with command info
            return processed

        except (AttributeError, TypeError) as e:
            self.logger.error(
                f"Command processing failed for phase '{phase}': {e}. "
                f"Falling back to raw commands (error detection may be impaired).",
                exc_info=True,
            )
            return raw_commands()

    def _validate_deployment_command(self, cmd_args: str) -> tuple[bool, str]:
        """Validate deployment command for common issues.

        Returns:
            Tuple of (is_valid, corrected_command)
        """
        validation_errors = []

        debug = self.logger.isEnabledFor(logging.DEBUG)
        if debug:
            self.logger.debug(
                "Validating command arguments: %s", masked_command_text(cmd_args)
            )

        # Decode HTML entities first
        import html

        decoded_cmd_args = html.unescape(cmd_args)
        if decoded_cmd_args != cmd_args:
            if debug:
                self.logger.debug(
                    "Decoded HTML entities in command: %s",
                    masked_command_text(decoded_cmd_args),
                )
            cmd_args = decoded_cmd_args

        # Check for @None placeholders
        if "@None" in cmd_args:
            validation_errors.append("Contains @None placeholders")

        # Check for unbalanced braces
        if cmd_args.count("{") != cmd_args.count("}"):
            validation_errors.append("Contains unbalanced braces")

        # Check for empty parameter values
        empty_params = re.findall(r"(\w+)=\s*(?=\s|\}|$)", cmd_args)
        if empty_params:
            validation_errors.append(f"Contains empty parameters: {empty_params}")

        # Check for malformed placeholders - updated to handle service names with valid
        # characters
        valid_placeholder_pattern = (
            r"@\{[a-zA-Z_][a-zA-Z0-9_-]*:[a-zA-Z_][a-zA-Z0-9_]*"
            r"(?:\[[a-zA-Z_][a-zA-Z0-9_]*\])?:[a-zA-Z_][a-zA-Z0-9_]*\}"
        )
        all_placeholders = re.findall(r"@\{[^}]+\}", cmd_args)
        if malformed := [
            p for p in all_placeholders if not re.match(valid_placeholder_pattern, p)
        ]:
            validation_errors.append(f"Contains malformed placeholders: {malformed}")

        if validation_errors:
            self.logger.error(
                "Command validation failed: %s",
                masked_command_text(", ".join(validation_errors)),
            )
            self.logger.error("Generated command: %s", masked_command_text(cmd_args))
            return False, cmd_args

        return True, cmd_args

    def _validate_shell_syntax(self, cmd_args: str) -> List[str]:
        """Validate shell syntax for common errors."""
        errors = []

        # Check for malformed redirections
        malformed_redirections = re.findall(r">\d+/", cmd_args)
        if malformed_redirections:
            errors.append(
                f"Malformed redirections: {malformed_redirections} (should be "
                "'2>/dev/null' or '> /dev/null 2>&1')"
            )

        # Check for unmatched quotes
        single_quotes = cmd_args.count("'")
        double_quotes = cmd_args.count('"')
        if single_quotes % 2 != 0:
            errors.append("Unmatched single quotes")
        if double_quotes % 2 != 0:
            errors.append("Unmatched double quotes")

        # Check for missing spaces in command chains
        if re.search(r"[^;]\s*;\s*[^;]", cmd_args):
            # This is actually correct, so let's check for missing spaces around
            # operators
            pass

        # Check for invalid path patterns
        invalid_paths = re.findall(r"/[^/\s]*[^/\s\w.-][^/\s]*", cmd_args)
        # Filter out valid special characters in paths
        actual_invalid = [p for p in invalid_paths if not re.match(r"^/[\w./-]*$", p)]
        if actual_invalid:
            errors.append(f"Potentially invalid paths: {actual_invalid}")

        # Check for command substitution issues
        if "`" in cmd_args and cmd_args.count("`") % 2 != 0:
            errors.append("Unmatched backticks in command substitution")

        return errors
