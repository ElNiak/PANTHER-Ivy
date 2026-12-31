"""A TLS server of the picotls shim reads its certificate, then its key file.

``create_0rtt`` and ``eavesdrop_server`` in ``tls_picotls.ivy`` each hold a C++
block that gives a server its certificate and key. The certificate comes from
``PANTHER_IVY_CERT_PATH`` and the key from ``PANTHER_IVY_KEY_PATH``; each has a
default path of its own, so one variable never decides where the other file
comes from, or whether it is read. A file that cannot be loaded ends the tester.

``ivyc`` copies the block into the C++ of a test only when the test calls the
action, so an error in it stops those tests alone: ``quic_server_test_0rtt``
calls ``create_0rtt``.

Each test takes one block out of the shim, compiles it into a harness whose two
loaders print the path they are given, and checks the paths, in order. That needs
a C++ compiler: without one, all tests but those of the shipped files skip.
"""

from pathlib import Path

import pytest

from ._ivy_extract_compile import compile_and_run

pytestmark = pytest.mark.unit

PANTHER_IVY_ROOT = Path(__file__).resolve().parents[1]
SHIM = PANTHER_IVY_ROOT / "ivy/include/1.7/tls_picotls.ivy"

INSTALLED = "/opt/panther_ivy/"
DEFAULT_CERT = INSTALLED + "protocol-testing/quic/leaf_cert.pem"
DEFAULT_KEY = INSTALLED + "protocol-testing/quic/leaf_cert.key"

# The action, and the text just before its block. Both blocks end where the
# action declares its session.
BLOCKS = {
    "create_0rtt": (
        "implement create_0rtt(",
        "// Read the certificate, if we are a server",
    ),
    "eavesdrop_server": (
        "implement eavesdrop_server(",
        "ctx->on_extension->cb = tls_on_extension_cb;",
    ),
}
BLOCK_END = "ptls_t *session;"

# Prints what the block loads, and marks a load into another context than the
# block's own. The first argument says whether the TLS instance is a server, the
# second names the one file that cannot be loaded, and the third is the error for
# it. The block's messages go to the same output. Its exit() becomes an
# exception, so that the harness itself always ends with 0.
HARNESS = """\
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <string>

struct ptls_context_t {};

static ptls_context_t own;
static const char *missing = "";
static int error = 0;

static int load(const char *kind, const char *path, ptls_context_t *ctx) {
    std::cout << kind << " " << path;
    std::cout << (ctx == &own ? "" : " into another context") << std::endl;
    return strcmp(path, missing) == 0 ? error : 0;
}

int ptls_load_certificates(ptls_context_t *ctx, char const *path) {
    return load("certificate", path, ctx);
}

int set_sign_certificate_from_key_file(char const *path, ptls_context_t *ctx) {
    return load("key", path, ctx);
}

#define exit(status) throw(int)(status)

void block(ptls_context_t *ctx, bool is_server) {
BODY
}

int main(int argc, char **argv) {
    std::cerr.rdbuf(std::cout.rdbuf());
    missing = argv[2];
    error = atoi(argv[3]);
    try {
        block(&own, strcmp(argv[1], "server") == 0);
        std::cout << "loaded" << std::endl;
    } catch (int status) {
        std::cout << "exit " << status << std::endl;
    }
    return 0;
}
"""

# The lines to compare. The block reports the certificate's load in RESULT, which
# one test compares too.
KEPT = ("certificate ", "key ", "loaded", "could not ", "exit ")
RESULT = "ptls_load_certificates result: "


def _between(text, start, end):
    """Return the text between ``start`` and the first ``end`` after it."""
    assert text.count(start) == 1, f"{text.count(start)} times: {start!r}"
    rest = text.split(start, 1)[1]
    assert end in rest, f"no {end!r} after {start!r}"
    return rest.split(end, 1)[0]


@pytest.fixture
def load(monkeypatch, tmp_path):
    """Return a function that runs one action's block and returns its lines."""

    def run(
        action,
        cert=None,
        key=None,
        base=None,
        role="server",
        missing="",
        error=-1,
        kept=KEPT,
    ):
        """Run the block with the three variables set, or absent for ``None``."""
        for name, value in (
            ("PANTHER_IVY_CERT_PATH", cert),
            ("PANTHER_IVY_KEY_PATH", key),
            ("PANTHER_IVY_BASE_DIR", base),
        ):
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)
        signature, before = BLOCKS[action]
        body = _between(SHIM.read_text(), signature, "\n    implement ")
        source = HARNESS.replace("BODY", _between(body, before, BLOCK_END))
        out = compile_and_run(
            source, tmp_path, args=(role, missing, str(error)), flags=("-std=c++11",)
        )
        return [line for line in out.splitlines() if line.startswith(kept)]

    return run


@pytest.mark.parametrize("action", BLOCKS)
@pytest.mark.parametrize(
    ("cert", "key"),
    [(None, None), ("/my.pem", None), (None, "/my.key"), ("/my.pem", "/my.key")],
    ids=["neither_set", "certificate_set", "key_set", "both_set"],
)
def test_each_file_comes_from_its_variable_or_its_default(load, action, cert, key):
    """Both files are read, and neither path depends on the other's variable."""
    assert load(action, cert=cert, key=key) == [
        f"certificate {cert or DEFAULT_CERT}",
        f"key {key or DEFAULT_KEY}",
        "loaded",
    ]


# picotls answers with a positive number for a file that holds no certificate
@pytest.mark.parametrize("action", BLOCKS)
@pytest.mark.parametrize("error", [-1, 563])
def test_a_certificate_that_cannot_be_loaded_ends_the_tester(load, action, error):
    """Both messages name the file, and the key file is not read any more."""
    lines = load(
        action,
        cert="/my.pem",
        missing="/my.pem",
        error=error,
        kept=(*KEPT, RESULT),
    )

    assert lines == [
        "certificate /my.pem",
        f"{RESULT}{error} for path: /my.pem",
        "could not load certificate file: /my.pem",
        "exit 1",
    ]


@pytest.mark.parametrize("action", BLOCKS)
@pytest.mark.parametrize("error", [-1, 563])
@pytest.mark.parametrize("cert", [None, "/my.pem"], ids=["default", "set"])
def test_a_key_that_cannot_be_loaded_ends_the_tester(load, action, cert, error):
    """That holds with the default certificate and with one from the variable."""
    assert load(action, cert=cert, missing=DEFAULT_KEY, error=error) == [
        f"certificate {cert or DEFAULT_CERT}",
        f"key {DEFAULT_KEY}",
        f"could not load key file: {DEFAULT_KEY}",
        "exit 1",
    ]


def test_a_0rtt_client_reads_neither_file(load):
    """``create_0rtt`` makes clients too, which have no certificate."""
    assert load("create_0rtt", role="client") == ["loaded"]


def test_a_0rtt_server_does_not_look_below_the_base_folder(load):
    """Its files come from their variables or their defaults alone."""
    assert load("create_0rtt", base="/base") == [
        f"certificate {DEFAULT_CERT}",
        f"key {DEFAULT_KEY}",
        "loaded",
    ]


@pytest.mark.parametrize(
    ("cert", "key"),
    [(None, None), ("/my.pem", None), (None, "/my.key"), ("/my.pem", "/my.key")],
    ids=["neither_set", "certificate_set", "key_set", "both_set"],
)
def test_the_eavesdropper_looks_below_the_base_folder_before_the_default(
    load, cert, key
):
    """A variable for the file itself still goes first, for that file alone."""
    assert load("eavesdrop_server", base="/base", cert=cert, key=key) == [
        f"certificate {cert or '/base/quic/leaf_cert.pem'}",
        f"key {key or '/base/quic/leaf_cert.key'}",
        "loaded",
    ]


@pytest.mark.parametrize("path", [DEFAULT_CERT, DEFAULT_KEY])
def test_the_default_files_are_shipped(path):
    """The image holds this repository in the folder that the defaults name."""
    assert (PANTHER_IVY_ROOT / path[len(INSTALLED) :]).is_file()
