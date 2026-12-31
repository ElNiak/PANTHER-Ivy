"""A tester whose preparation fails reports that failure to its caller.

``_do_prepare`` hands the error to ``handle_error`` as a CRITICAL service-start
error. With fast-fail on, the caller gets it wrapped in a ``PantherException``
that carries its message and category; with fast-fail off, it gets the error as
raised.
"""

from types import SimpleNamespace

import pytest
from panther.core.exceptions.fast_fail import (
    ErrorCategory,
    ErrorSeverity,
    FastFailHandler,
    PantherException,
)
from panther.plugins.services.testers.panther_ivy.panther_ivy import (
    PantherIvyServiceManager,
)

FAILURE = "submodule ivy: no such remote"


def tester_that_cannot_prepare(fast_fail):
    """Return a tester whose submodules fail to build, and the failure."""
    failure = RuntimeError(FAILURE)

    def build_submodules():
        raise failure

    manager = PantherIvyServiceManager.__new__(PantherIvyServiceManager)
    manager.service_name = "ivy_server"
    manager.service_config_to_test = SimpleNamespace(build_submodules=True)
    manager.event_emitter = None
    manager.fast_fail_handler = FastFailHandler(enabled=fast_fail)
    manager.build_submodules = build_submodules
    return manager, failure


def test_with_fast_fail_the_caller_gets_the_failure_as_a_service_start_error():
    """The wrapping error names the failure and is a critical service start."""
    manager, _ = tester_that_cannot_prepare(fast_fail=True)

    with pytest.raises(PantherException, match=FAILURE) as raised:
        manager._do_prepare()

    assert raised.value.category == ErrorCategory.SERVICE_START
    assert raised.value.severity == ErrorSeverity.CRITICAL


def test_without_fast_fail_the_caller_gets_the_failure_itself():
    """The handler keeps it as a service-start error, and it is raised as it is."""
    manager, failure = tester_that_cannot_prepare(fast_fail=False)

    with pytest.raises(RuntimeError) as raised:
        manager._do_prepare()

    assert raised.value is failure
    [(_, kept)] = manager.fast_fail_handler.error_history
    assert kept.category == ErrorCategory.SERVICE_START
