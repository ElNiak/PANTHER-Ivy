"""Runner API: generate test execution commands and parse results."""
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ._shared import (
    VERDICT_INCONCLUSIVE,
    VERDICT_IUT_CRASH,
    VERDICT_NON_COMPLIANT,
    VERDICT_NO_VIOLATION_FOUND,
    VERDICT_TESTER_CRASH,
    detect_role,
    determine_verdict,
    is_unset_seed,
    pick_seed,
    seed_warning,
)

from .compiler import generate_compile_commands
from .discovery import detect_from_path
from .types import CommandResult, TestRunResult


def _note(text: str) -> None:
    """Write a line on stderr, or nowhere when the process has no stderr.

    Not a logger: the console log handler writes to stdout, which carries the
    JSON that ``panther ivy`` prints. ``print`` would write there too for a
    stderr of None.
    """
    if sys.stderr is not None:
        print(text, file=sys.stderr)


def _settings_of_version(
    version: str, protocol: str, test_name: str
) -> Tuple[List[str], Dict[str, str], str]:
    """Return what a named version gives to a test that runs alone.

    The values are read from the version file of an experiment, with an
    experiment's loader. Only a QUIC test takes any; for another protocol a note,
    which goes to stderr too, says that the version changes nothing.

    Args:
        version: The version's name.
        protocol: The protocol whose version it is.
        test_name: The test's name, which tells the tester's role.

    Returns:
        The options for the test's command, its environment variables, and the
        note, which is empty for a QUIC test.

    Raises:
        ValueError: If the protocol has no file of exactly that name, if the file
            cannot be read as a version, or if a QUIC file lacks one of the three
            values.
    """
    # Imported here because they come with PANTHER, which the rest of this API does
    # not need
    import yaml

    from ..config_schema import VERSION_CONFIGS_DIR, PantherIvyConfig

    # The names are compared, and not the paths: a name such as ../bgp/rfc4271 is a
    # path to a file, and so is RFC9000 on a disk that ignores case
    files = (VERSION_CONFIGS_DIR / protocol.lower()).glob("*.yaml")
    names = sorted(file.stem for file in files)
    if version not in names:
        raise ValueError(
            f"version {version!r}: panther_ivy has no version file of that name for "
            f"protocol {protocol}; it has: {', '.join(names) or 'none'}"
        )
    try:
        loaded = PantherIvyConfig.load_version(version=version, protocol_name=protocol)
    except (
        OSError,
        yaml.YAMLError,
        AttributeError,
        TypeError,
        ValueError,
    ) as exc:
        # The last three: YAML that is no mapping, or that holds a wrong type
        raise ValueError(
            f"version {version!r}: panther_ivy cannot read its version file for "
            f"protocol {protocol}: {' '.join(str(exc).split())}"
        ) from exc

    if protocol.lower() != "quic":
        note = (
            f"{test_name} runs as it does without a version: a test of {protocol} "
            f"that runs alone takes nothing from the version {version}"
        )
        _note(note)
        return [], {}, note
    # As in an experiment, the block of the tester's own role goes before the
    # parameters. The tester is the server of a test of a client.
    is_server = detect_role(test_name) == "client"
    block = (loaded.server if is_server else loaded.client) or {}
    iversion = block.get("iversion", (loaded.parameters or {}).get("iversion"))
    if isinstance(iversion, dict):
        iversion = iversion.get("value")

    variables = {
        name: (loaded.env or {}).get(name) for name in ("INITIAL_VERSION", "TEST_ALPN")
    }
    values = {"iversion": iversion, **variables}
    missing = [
        name
        for name, value in values.items()
        if value in (None, "") or isinstance(value, (dict, list))
    ]
    if missing:
        raise ValueError(
            f"version {version!r}: panther_ivy's version file for protocol {protocol} "
            f"does not set {', '.join(missing)}"
        )
    return (
        [f"iversion={iversion}"],
        {name: str(value) for name, value in variables.items()},
        "",
    )


def generate_test_commands(
    ivy_file: Path,
    protocol: Optional[str] = None,
    version: Optional[str] = None,
    seed: Optional[int] = None,
    iterations: int = 1,
    target_addr: Optional[str] = None,
    build_mode: str = "",
    test_iters: int = 300,
    *,
    base_path: str,
) -> TestRunResult:
    """Generate full test execution commands (compile + run).

    Args:
        ivy_file: Path to the .ivy source file.
        protocol: Protocol name. Auto-detected if None.
        version: The version that a QUIC test speaks: its file gives the
            command's ``iversion`` and the run's INITIAL_VERSION and TEST_ALPN,
            as in an experiment. None sets none of them, and the tester speaks
            its own default, version 1. A test of another protocol takes nothing
            from its version, which must have a file all the same; the result's
            ``version_note`` says so.
        seed: Seed of the tester's random draws. For QUIC, 0 or None picks a
            new number and writes it on stderr; for another protocol, None
            leaves the tester's own default, 1.
        iterations: Number of cycles of the tester, in place of
            ``test_iters``, when above 1. The test itself runs once.
        target_addr: Target service address (IP).
        build_mode: Z3 build mode.
        test_iters: Internal Ivy iterations per compilation.
        base_path: Base protocol-testing path. Required (no default).

    Returns:
        TestRunResult with compile and run phases.

    Raises:
        ValueError: If base_path is None, if the protocol cannot be detected, or
            if the named version has no file, or one that cannot be read or sets
            too little.
    """
    if base_path is None:
        raise ValueError("base_path is required and cannot be None")

    # Auto-detect protocol if needed
    if protocol is None:
        detected = detect_from_path(ivy_file)
        protocol = detected["protocol"]

    test_name = Path(ivy_file).stem

    # Before any other command: a version that cannot be run stops here
    options, variables, version_note = [], {}, ""
    if version:
        options, variables, version_note = _settings_of_version(
            version, protocol, test_name
        )

    # Generate compile commands
    compile_result = generate_compile_commands(
        ivy_file=ivy_file,
        protocol=protocol,
        version=version,
        build_mode=build_mode,
        test_iters=test_iters,
        base_path=base_path,
    )

    protocol_dir = f"{base_path}/{protocol}"

    build_dir = f"{protocol_dir}/build"

    # Construct test binary invocation
    run_args = [f"./{test_name}", *options]
    if protocol.lower() == "quic":
        if is_unset_seed(seed):
            seed = pick_seed()
            _note(f"{test_name} runs with the new random seed {seed}")
        elif warning := seed_warning(seed):
            _note(f"warning: {test_name}: {warning}")
    if seed is not None:
        run_args.append(f"seed={seed}")
    if target_addr:
        run_args.append(f"server_addr={target_addr}")
    if iterations > 1:
        run_args.append(f"iters={iterations}")

    run_cmd = " ".join(run_args)

    run_commands = CommandResult(
        commands=[run_cmd],
        environment={**compile_result.compile_commands.environment, **variables},
        working_dir=build_dir,
    )

    return TestRunResult(
        compile=compile_result, run_commands=run_commands, version_note=version_note
    )


def parse_test_output(stdout: str, stderr: str = "") -> Dict:
    """Parse Ivy test binary output into structured results.

    Delegates to _shared.determine_verdict() for the core logic, then maps
    internal verdict names to API-level names:
    - TESTER_CRASH / IUT_CRASH -> "CRASH"
    - INCONCLUSIVE / UNKNOWN -> "INCONCLUSIVE", each with its own details

    Args:
        stdout: Standard output from the test binary.
        stderr: Standard error from the test binary.

    Returns:
        Dict with keys: passed (bool), verdict (str), details (str).
    """
    result = determine_verdict(stdout, stderr)
    internal_verdict = result["verdict"]

    # Map internal verdicts to API-level names
    if internal_verdict in (VERDICT_TESTER_CRASH, VERDICT_IUT_CRASH):
        verdict = "CRASH"
        passed = False
        details = "Test binary crashed"
    elif internal_verdict == VERDICT_NON_COMPLIANT:
        verdict = "NON_COMPLIANT"
        passed = False
        # Each detail names the failure's kind (assertion or assumption), its
        # site and its source text.
        details = "; ".join(result["details"])
    elif internal_verdict == VERDICT_NO_VIOLATION_FOUND:
        verdict = "NO_VIOLATION_FOUND"
        passed = True
        details = "Test completed successfully"
    elif internal_verdict == VERDICT_INCONCLUSIVE:
        verdict = "INCONCLUSIVE"
        passed = False
        # The details name why the run did not test the IUT.
        details = "; ".join(result["details"])
    else:
        verdict = "INCONCLUSIVE"
        passed = False
        details = "No test execution evidence found"

    return {
        "passed": passed,
        "verdict": verdict,
        "details": details,
    }
