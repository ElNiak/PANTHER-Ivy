"""Shared pure functions for panther_ivy verdict determination and role helpers.

Single source of truth for verdict logic, regex patterns, crash indicators,
and role utilities. Zero PANTHER imports - these are standalone pure functions.
"""
import re
from typing import Dict, List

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
FAILURE_SITE_PATTERN = re.compile(r"\S+\.ivy: line \d+")
TEST_COMPLETED_PATTERN = re.compile(r"test_completed")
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
    "aborted",
    "std::bad_alloc",
]

CRASH_INDICATORS_IUT = [
    "connection reset",
    "connection refused",
    "broken pipe",
    "timed out",
]


# What each kind of failure means, for the detail a reader acts on.
_FAILURE_KINDS = {
    "Assertion": "a requirement on a message the IUT sent was not met",
    "Assumption": "a tester generator guard or a _finalize check failed",
}


def _describe_failures(kind: str, contents: List[str]) -> List[str]:
    """Pair Ivy's site and source-text lines into one detail per failure.

    Args:
        kind: "Assertion" or "Assumption".
        contents: The text inside each matched ``..._failed(...)`` line, in
            stdout order.

    Returns:
        One detail line per failure, naming the kind, the site and the
        source text when Ivy printed them.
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
    details = []
    for site, source in failures:
        head = f"{kind} failed at {site}" if site else f"{kind} failed"
        body = f": {source}" if source else ""
        details.append(f"{head}{body} -- {_FAILURE_KINDS[kind]}")
    return details


def determine_verdict(stdout: str, stderr: str) -> Dict[str, object]:
    """Determine Ivy test verdict from stdout/stderr output.

    Verdict precedence:
    1. assertion_failed(...) or assumption_failed(...) in stdout -> NON_COMPLIANT
    2. Tester crash (segfault/SIGSEGV/dumped core) -> TESTER_CRASH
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
    rejected a message the IUT sent; an assumption_failed line is the tester's
    own generator guard or a ``_finalize`` check. Either way Ivy prints the
    line and then exits with code 1, before test_completed: that exit is the
    tester stopping on the evidence, not a cut-off, so rule 1 outranks rule 4.

    Rule 2 sits above rules 3 and 4 deliberately. A tester that died cannot
    certify compliance, because the crash may have prevented it from ever
    reaching the violation. It stays below rule 1 because a failed requirement
    is a violation the tester positively observed before dying.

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
        # code 1 right after printing it, so no test_completed follows.
        verdict = VERDICT_NON_COMPLIANT
        details.extend(_describe_failures("Assertion", assertion_contents))
        details.extend(_describe_failures("Assumption", assumption_contents))
    else:
        # A crashed tester can NEVER certify compliance. This check used to sit
        # behind `if verdict == VERDICT_UNKNOWN`, i.e. AFTER the two
        # NO_VIOLATION_FOUND heuristics below, so any protocol activity emitted
        # before the crash masked it completely. Measured 2026-09-09:
        # bgp_speaker_test_join segfaulted in Z3 after 4 generation cycles and
        # was reported as NO_VIOLATION_FOUND / "All tests passed successfully",
        # success_rate 100% -- a false PASS from a run whose tester died.
        tester_crash = next(
            (i for i in CRASH_INDICATORS_TESTER if i in combined), None
        )
        if tester_crash is not None:
            verdict = VERDICT_TESTER_CRASH
            details.append(f"Crash indicator: {tester_crash}")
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
            iut_crash = next(
                (i for i in CRASH_INDICATORS_IUT if i in combined), None
            )
            if iut_crash is not None:
                verdict = VERDICT_IUT_CRASH
                details.append(f"IUT crash indicator: {iut_crash}")

    return {
        "verdict": verdict,
        "details": details,
        "assumption_failures": assumption_failures,
        "assertion_failures": assertion_failures,
    }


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
