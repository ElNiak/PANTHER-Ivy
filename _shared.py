"""Shared pure functions for panther_ivy verdict determination and role helpers.

Single source of truth for verdict logic, regex patterns, crash indicators,
and role utilities. Zero PANTHER imports - these are standalone pure functions.
"""
import re
import secrets
from typing import Dict, List, Optional, Tuple

# -- Verdict constants --
VERDICT_NON_COMPLIANT = "NON_COMPLIANT"
VERDICT_NO_VIOLATION_FOUND = "NO_VIOLATION_FOUND"
VERDICT_TESTER_CRASH = "TESTER_CRASH"
VERDICT_IUT_CRASH = "IUT_CRASH"
VERDICT_UNKNOWN = "UNKNOWN"
# The tester never printed test_completed, so the run did not test the IUT.
VERDICT_INCONCLUSIVE = "INCONCLUSIVE"

# -- Pre-compiled patterns --
# Ivy's generated test prints each failed requirement as two stdout lines, the
# site and then the requirement's source text (ivy_to_cpp.py, ivy_assert and
# ivy_assume). The source text may itself hold parentheses, so a match runs to
# the last ")" on its line; "." never crosses a newline.
ASSUMPTION_FAILED_PATTERN = re.compile(r"assumption_failed\((.*)\)")
ASSERTION_FAILED_PATTERN = re.compile(r"assertion_failed\((.*)\)")
# The path of a site may hold blanks.
FAILURE_SITE_PATTERN = re.compile(r".+\.ivy: line \d+")
TEST_COMPLETED_PATTERN = re.compile(r"test_completed")
# A BLE run that did not test its target prints test_inconclusive(<cause>) on
# its own stdout line instead of test_completed. QUIC testers
# that send early data, and the early-data pair's script, print it when the run
# cannot test the server: for example, there is no usable session ticket, the
# server refuses the early data or resets every request, a file cannot be
# written, the environment does not name a file, the tester has no key to
# encrypt the early data with, or the time limit ends the run. A test that sends
# a server's stored token prints it when there is no stored token to send, when
# the server answers with a Retry, and when the server closes a connection
# without an error, or the steps run out, before both clients have a full
# answer. The early-data test of a client prints it when the run shows
# nothing about the client's early data. Any QUIC tester prints it when two
# connection identifiers end in the same 16 bytes, because it cannot tell them
# apart, and when the tested program resets the connection, unless the test
# waits for a silent close. A cause carries its own parentheses, as in
# link_lost(reason=0x08), so the group runs to the last ")" on the line: the
# marker's outer pair.
TEST_INCONCLUSIVE_PATTERN = re.compile(
    r"^test_inconclusive\((.*)\)[ \t\r]*$", re.MULTILINE
)
PROTOCOL_ACTIVITY_PATTERN = re.compile(r"^[<>]\s", re.MULTILINE)

# -- Crash indicators --
CRASH_INDICATORS_TESTER = [
    "segmentation fault",
    "sigsegv",
    "sigabrt",
    "core dumped",
    # `timeout(1)` reports a core-generating signal as
    #   "timeout: the monitored command dumped core"
    # -- the words are the other way round from the shell's
    # "Segmentation fault (core dumped)", so "core dumped" alone never matched
    # it. Every Ivy test runs under `timeout`, so this was the wording that
    # actually occurred in practice and it went undetected.
    "dumped core",
    "std::bad_alloc",
]

# A shell's report of a process killed by SIGABRT: dash prints "Aborted" or
# "Aborted (core dumped)" and no more on a line, bash prints
# "<shell>: line N: <pid> Aborted <command>". The word in any other line is no
# crash: folly prints "*** Aborted at ..." when a process receives SIGTERM, a
# program may write "Aborted: <reason>", and a connection or a stream can be
# aborted in a healthy run. Case is kept.
SHELL_ABORT_PATTERN = re.compile(
    r"^(?:Aborted(?: \(core dumped\))?[ \t\r]*$|.*\bline \d+:\s+\d+\s+Aborted\b)",
    re.MULTILINE,
)

CRASH_INDICATORS_IUT = [
    "connection reset",
    "connection refused",
    "broken pipe",
    "timed out",
]


# What a failed assertion means, for the detail a reader acts on.
_ASSERTION_MEANING = "a requirement on a message the IUT sent was not met"

# What a failed assumption means, by the case Ivy's stderr flags name.
_ASSUMPTION_MEANINGS = {
    "finalize": "a _finalize check failed",
    "guard": (
        "a tester generator guard failed while the tester was generating its own"
        " message: the run did not test the IUT"
    ),
    "received": "a check on a message the IUT sent failed",
    "unknown": (
        "outside _finalize: a generator guard or a check on a message the IUT sent"
    ),
}

# Ivy's ivy_assume writes four stderr lines per failed assumption: the
# requirement's source text, "<site>: error: assumption failed",
# "is_LineInFinalizeAction: 0|1" and "is_generating: 0|1". The site is the one
# its stdout line names. Older testers print no generating line.
_ASSUMPTION_ERROR_SUFFIX = ": error: assumption failed"
_FINALIZE_FLAG = "is_LineInFinalizeAction: "
_GENERATING_FLAG = "is_generating: "


def _pair_failures(contents: List[str]) -> List[Tuple[str, str]]:
    """Pair Ivy's site and source-text lines into one entry per failure.

    Args:
        contents: The text inside each matched ``..._failed(...)`` line, in
            stdout order.

    Returns:
        One (site, source) pair per failure; either is "" when Ivy did not
        print it.
    """
    failures: List[List[str]] = []
    for content in contents:
        text = content.strip().strip('"')
        if FAILURE_SITE_PATTERN.fullmatch(text):
            failures.append([text, ""])
        elif failures and failures[-1][0] and not failures[-1][1]:
            failures[-1][1] = text
        else:
            failures.append(["", text])
    return [(site, source) for site, source in failures]


def _describe(kind: str, site: str, source: str, meaning: str) -> str:
    """Write one failure's detail: its kind, site, source text and meaning."""
    head = f"{kind} failed at {site}" if site else f"{kind} failed"
    body = f": {source}" if source else ""
    return f"{head}{body} -- {meaning}"


def _assumption_flags(stderr: str) -> Dict[str, List[Dict[str, Optional[bool]]]]:
    """Read the flags Ivy printed on stderr for each failed assumption.

    A block starts at a "<site>: error: assumption failed" line and takes the
    flag lines that follow it, up to the next such line.

    Args:
        stderr: Standard error from the test binary.

    Returns:
        For each site, its blocks in stderr order, each with a ``finalize``
        and a ``generating`` flag; a flag is None when Ivy printed none.
    """
    blocks: Dict[str, List[Dict[str, Optional[bool]]]] = {}
    current: Optional[Dict[str, Optional[bool]]] = None
    for line in (stderr or "").splitlines():
        line = line.strip()
        if line.endswith(_ASSUMPTION_ERROR_SUFFIX):
            current = {"finalize": None, "generating": None}
            blocks.setdefault(line[: -len(_ASSUMPTION_ERROR_SUFFIX)], []).append(
                current
            )
        elif current is not None:
            for key, prefix in (
                ("finalize", _FINALIZE_FLAG),
                ("generating", _GENERATING_FLAG),
            ):
                if line.startswith(prefix) and current[key] is None:
                    current[key] = _flag_value(line[len(prefix) :])
    return blocks


def _flag_value(text: str) -> Optional[bool]:
    """Read one of Ivy's 0/1 flags; None for anything else."""
    return {"0": False, "1": True}.get(text.strip())


def _assumption_case(flags: Optional[Dict[str, Optional[bool]]]) -> str:
    """Name a failed assumption's case from its stderr flags.

    Args:
        flags: The failure's stderr block, or None when it has none.

    Returns:
        "finalize" when Ivy flagged a ``_finalize`` check, whatever the
        generating flag says. Outside ``_finalize``: "guard" when the tester
        was generating its own message, "received" when it was checking one
        the IUT sent, and "unknown" when Ivy printed no flag to say which.
    """
    if flags is None or flags["finalize"] is None:
        return "unknown"
    if flags["finalize"]:
        return "finalize"
    if flags["generating"] is None:
        return "unknown"
    return "guard" if flags["generating"] else "received"


def _describe_assumptions(contents: List[str], stderr: str) -> List[Tuple[str, str]]:
    """Write one detail per failed assumption, naming its case.

    The k-th failure at a site takes the k-th stderr block at that site; a
    failure with no site, or no block, has no flags.

    Args:
        contents: The text inside each matched ``assumption_failed(...)``
            line, in stdout order.
        stderr: Standard error from the test binary.

    Returns:
        One (case, detail line) pair per failure.
    """
    blocks = _assumption_flags(stderr)
    seen: Dict[str, int] = {}
    described = []
    for site, source in _pair_failures(contents):
        flags = None
        if site:
            index = seen.get(site, 0)
            seen[site] = index + 1
            site_blocks = blocks.get(site, [])
            if index < len(site_blocks):
                flags = site_blocks[index]
        case = _assumption_case(flags)
        detail = _describe("Assumption", site, source, _ASSUMPTION_MEANINGS[case])
        described.append((case, detail))
    return described


def determine_verdict(stdout: str, stderr: str) -> Dict[str, object]:
    """Determine Ivy test verdict from stdout/stderr output.

    Verdict precedence:
    1. assertion_failed(...) or assumption_failed(...) in stdout -> NON_COMPLIANT,
       or INCONCLUSIVE when every failure is a tester generator guard
    2. Tester crash (segfault/SIGSEGV/dumped core, or a shell's "Aborted"
       report) -> TESTER_CRASH
    2a. test_inconclusive(<cause>) line in stdout -> INCONCLUSIVE, the cause
       as the detail
    3. test_completed in stdout -> NO_VIOLATION_FOUND
    4. Protocol activity (</>  lines) without test_completed -> INCONCLUSIVE
    5. IUT crash (connection reset/timeout, nothing else matched) -> IUT_CRASH
    6. No output -> UNKNOWN

    Rule 4 is not a pass. Ivy's generated test prints test_completed after it
    finalizes, every time, so protocol activity without it means the tester
    was cut off before its test ended (a wait shorter than its start, a
    teardown while it was solving): it did not test the IUT.

    Rule 1 reads both of Ivy's failure lines. An assertion_failed line is a
    ``require`` in a monitor on a message the tester received, so the tester
    rejected a message the IUT sent; Ivy then exits with code 1, before
    test_completed. An assumption_failed line is a ``_finalize`` check, a
    tester generator guard, or a ``require`` that both paths run, checked on a
    message the IUT sent. Ivy's stderr says which: a failed ``_finalize``
    check prints "is_LineInFinalizeAction: 1" and the run goes on to
    test_completed; any other prints 0 and exits with code 1, and then
    "is_generating: 1" for a generator guard, 0 for a check on a message the
    IUT sent. Each detail names its case from those flags. A run whose only
    failures are generator guards is INCONCLUSIVE: the tester stopped on its
    own limit and the IUT was not shown wrong. A failure with no generating
    line (an older tester) stays NON_COMPLIANT, as does any run with another
    failure. An exit on a failure is the tester stopping, not a cut-off, so
    rule 1 outranks rule 4.

    Rule 2 sits above rules 3 and 4 deliberately. A tester that died cannot
    certify compliance, because the crash may have prevented it from ever
    reaching the violation. It stays below rule 1 because a failed requirement
    is a violation the tester positively observed before dying.

    Rule 2a is the marker a BLE tester prints, in place of test_completed,
    when its run did not test its target: the link never came up or was
    lost, the IUT legally refused the target request, the H4 socket failed,
    or the simulation ended first. Each detail is one cause, such as
    ``link_lost(reason=0x08)``. QUIC testers that send early data and the
    early-data pair's script print it as well, when the run cannot test the
    server: for example, there is no usable session ticket, the server refuses
    the early data (then test_completed follows), a file cannot be written, the
    tester has no key to encrypt the early data with, the server closes one of
    the two connections too early (test_completed follows only for the second
    one), or the time limit ends one of them. The early-data test of a client
    prints it when the run shows nothing about the client's early data
    (test_completed follows). A test that sends a server's stored token prints
    it when there is no stored token to send, when the server answers with a
    Retry, and when the server closes a connection without an error, or the
    steps run out, before both clients have a full answer. When the time limit
    comes first, there is no such line and rule 4 holds. Any QUIC tester prints
    it when two connection identifiers end in the same 16 bytes, because it
    cannot tell them apart, and when the tested program resets the connection,
    unless the test waits for a silent close.

    Args:
        stdout: Standard output from the test binary.
        stderr: Standard error from the test binary.

    Returns:
        Dict with keys: verdict (str), details (list[str]),
        assumption_failures (list[str]), assertion_failures (list[str]). Each
        failures entry is one matched stdout line; a failure is two of them.
    """
    verdict = VERDICT_UNKNOWN
    details: List[str] = []
    assumption_failures: List[str] = []
    assertion_failures: List[str] = []

    has_stdout = bool(stdout and stdout.strip())
    has_stderr = bool(stderr and stderr.strip())

    if not has_stdout and not has_stderr:
        return {
            "verdict": VERDICT_UNKNOWN,
            "details": ["No stdout/stderr output available"],
            "assumption_failures": [],
            "assertion_failures": [],
        }

    combined = ((stdout or "") + "\n" + (stderr or "")).lower()

    assertion_contents: List[str] = []
    assumption_contents: List[str] = []
    if has_stdout:
        for match in ASSERTION_FAILED_PATTERN.finditer(stdout):
            assertion_failures.append(match.group(0))
            assertion_contents.append(match.group(1))
        for match in ASSUMPTION_FAILED_PATTERN.finditer(stdout):
            assumption_failures.append(match.group(0))
            assumption_contents.append(match.group(1))

    if assertion_failures or assumption_failures:
        # A violation the tester actually observed is authoritative, even if the
        # process later died: the evidence was already produced. Ivy exits with
        # code 1 right after printing it, except after a _finalize check,
        # where test_completed follows.
        assumptions = _describe_assumptions(assumption_contents, stderr)
        # A failed generator guard is the tester stopping on its own limit:
        # it did not test the IUT. Any other failure is evidence against it.
        only_guards = not assertion_failures and all(
            case == "guard" for case, _ in assumptions
        )
        verdict = VERDICT_INCONCLUSIVE if only_guards else VERDICT_NON_COMPLIANT
        details.extend(
            _describe("Assertion", site, source, _ASSERTION_MEANING)
            for site, source in _pair_failures(assertion_contents)
        )
        details.extend(detail for _, detail in assumptions)
    else:
        # A crashed tester can NEVER certify compliance. This check used to sit
        # behind `if verdict == VERDICT_UNKNOWN`, i.e. AFTER the two
        # NO_VIOLATION_FOUND heuristics below, so any protocol activity emitted
        # before the crash masked it completely. In one run,
        # bgp_speaker_test_join segfaulted in Z3 after 4 generation cycles and
        # was reported as NO_VIOLATION_FOUND / "All tests passed successfully",
        # success_rate 100% -- a false PASS from a run whose tester died.
        tester_crash = next((i for i in CRASH_INDICATORS_TESTER if i in combined), None)
        if tester_crash is None and SHELL_ABORT_PATTERN.search(
            (stdout or "") + "\n" + (stderr or "")
        ):
            tester_crash = "Aborted"
        inconclusive_causes = (
            [m.group(1) for m in TEST_INCONCLUSIVE_PATTERN.finditer(stdout)]
            if has_stdout
            else []
        )
        if tester_crash is not None:
            verdict = VERDICT_TESTER_CRASH
            details.append(f"Crash indicator: {tester_crash}")
        elif inconclusive_causes:
            verdict = VERDICT_INCONCLUSIVE
            details.extend(inconclusive_causes)
        elif has_stdout and TEST_COMPLETED_PATTERN.search(stdout):
            verdict = VERDICT_NO_VIOLATION_FOUND
            details.append("test_completed marker found, no assumption failures")
        elif has_stdout and PROTOCOL_ACTIVITY_PATTERN.search(stdout):
            verdict = VERDICT_INCONCLUSIVE
            details.append(
                "Protocol activity detected but the tester never printed "
                "test_completed: the run did not test the IUT"
            )
        else:
            # IUT indicators stay LAST on purpose. "connection reset" and
            # "broken pipe" occur during ordinary BGP session teardown
            # [rfc4271:6.7], so promoting them would manufacture IUT_CRASH
            # verdicts on healthy runs. Only reach for them when nothing else
            # explains the output.
            iut_crash = next((i for i in CRASH_INDICATORS_IUT if i in combined), None)
            if iut_crash is not None:
                verdict = VERDICT_IUT_CRASH
                details.append(f"IUT crash indicator: {iut_crash}")

    return {
        "verdict": verdict,
        "details": details,
        "assumption_failures": assumption_failures,
        "assertion_failures": assertion_failures,
    }


# The tester reads its seed= option with atoi, into a C int.
MAX_SEED = 2**31 - 1


def is_unset_seed(seed: object) -> bool:
    """Say whether a seed asks for a new number: 0, "0", empty or missing.

    Args:
        seed: The value that the configuration gives, or None.

    Returns:
        True when no number of the user's own is set.
    """
    return not seed or str(seed).strip() in ("", "0")


def pick_seed() -> int:
    """Pick a new seed for one run of a tester.

    Returns:
        A number from 1 to ``MAX_SEED``, from the system's random source.
    """
    return secrets.randbelow(MAX_SEED) + 1


def _seed_number(seed: object) -> Optional[int]:
    """Return the number of a seed, or None when the tester cannot take it."""
    # Ten digits hold MAX_SEED, and int() refuses a text of thousands of them
    number = re.fullmatch(r"0*([1-9][0-9]{0,9})", str(seed))
    if number and int(number[1]) <= MAX_SEED:
        return int(number[1])
    return None


def replay_seed(seed: object, number: int) -> object:
    """Return the seed of one replay of a test.

    Args:
        seed: The seed that the test's configuration gives, or None.
        number: The replay's number, from 1.

    Returns:
        A new number when no seed is set. The first replay gets a set seed as
        it is, and replay k that number plus k - 1, where 1 comes after
        ``MAX_SEED``. A seed that is not a whole number from 1 to ``MAX_SEED``
        stays as it is.
    """
    if is_unset_seed(seed):
        return pick_seed()
    first = _seed_number(seed)
    if number == 1 or first is None:
        return seed
    return (first + number - 2) % MAX_SEED + 1


def seed_warning(seed: object) -> Optional[str]:
    """Say what a set seed does that is not a whole number the tester can take.

    Args:
        seed: A seed that is set, as the command will hold it.

    Returns:
        A sentence that names the seed, or None for a whole number from 1 to
        ``MAX_SEED``.
    """
    if _seed_number(seed) is not None:
        return None
    return (
        f"the seed {str(seed)!r} is not a whole number from 1 to {MAX_SEED}. It is "
        "passed on as it is; the tester reads what is no number as 0, and every run "
        "with this seed repeats the same draws"
    )


def oppose_role(role: str) -> str:
    """Return the opposite role.

    When testing a server IUT, Ivy acts as client (and vice versa).
    """
    return "client" if role == "server" else "server"


def classify_endpoint_type(test_name: str, role_name: str) -> str:
    """Classify a test into its endpoint type for directory-based filtering.

    Uses the naming convention ``{protocol}_{endpoint}_test_{scenario}`` to
    extract the endpoint.  Only underscore-delimited segments **before** the
    first ``test`` segment are considered keywords.  This prevents scenario
    words like ``mim`` in ``quic_client_test_0rtt_mim_replay`` from causing
    a misclassification.

    Checks keywords in priority order: mim > client > server > attacker.
    First match wins. Falls back to oppose_role() when no keyword matches.

    Returns 'mim', 'client', or 'server'. The 'attacker' keyword maps to
    'server' because attacker tests live in server_tests/.
    """
    segments = test_name.lower().split("_")

    # Identify endpoint segments: everything before the first "test" segment.
    # E.g., quic_client_test_0rtt_mim_replay -> segments before "test" = {quic, client}
    try:
        test_idx = segments.index("test")
        endpoint_segments = set(segments[:test_idx])
    except ValueError:
        # No "test" segment found; fall back to checking all segments.
        endpoint_segments = set(segments)

    for keyword, result in [
        ("mim", "mim"),
        ("client", "client"),
        ("server", "server"),
        ("attacker", "server"),
    ]:
        if keyword in endpoint_segments:
            return result
    return oppose_role(role_name)


def detect_role(test_name: str) -> str:
    """Infer role from test name convention: *_server_* or *_client_*."""
    if "_server_" in test_name or test_name.endswith("_server"):
        return "server"
    if "_client_" in test_name or test_name.endswith("_client"):
        return "client"
    return "unknown"
