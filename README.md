# Panther Ivy Tester

PANTHER-Ivy is a fork of [Ivy](https://github.com/kenmcmil/ivy), the formal specification language and its tools. [PANTHER](https://github.com/ElNiak/PANTHER) uses it as its tester: it checks implementations of network protocols against formal models of the protocols, which are in `protocol-testing/`.

> [!NOTE]
> "Plugin Information"
> **Plugin Type**: Service (Tester)
> **Source Location**: `panther/plugins/services/testers/panther_ivy/` in the PANTHER repository, as a git submodule

> [!WARNING]
> "Advanced Testing Tool"
> Ivy integration requires formal protocol specifications and is intended for advanced users familiar with formal verification methods. For basic protocol testing, consider using standard IUT plugins first.

IVy is a research tool intended to allow interactive development of
protocols and their proofs of correctness and to provide a platform
for developing and experimenting with automated proof techniques. In particular, IVy provides interactive visualization of automated
proofs, and supports a use model in which the human protocol designer and the automated tool interact to expose errors and prove
correctness.

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.10819552.svg)](https://doi.org/10.5281/zenodo.10819552)

![Python](https://img.shields.io/badge/python-3670A0?style=for-the-badge&logo=python&logoColor=ffdd54) ![Docker](https://img.shields.io/badge/docker-%230db7ed.svg?style=for-the-badge&logo=docker&logoColor=white) ![C++](https://img.shields.io/badge/c++-%2300599C.svg?style=for-the-badge&logo=c%2B%2B&logoColor=white) ![Debian](https://img.shields.io/badge/Debian-D70A53?style=for-the-badge&logo=debian&logoColor=white)



## Requirements and Dependencies

The plugin requires:

- **Ivy**: The Ivy formal verification framework
- **Python**: Python 3.10 or higher. The language server (`submodules/ivy-lsp`), and with it the Claude Code plugin and the VS Code extension, needs 3.11
- **Protocol Model**: Formal specification of the protocol in Ivy language
- **Build Tools**: C++ compiler and related development tools

To set it up, install PANTHER from source with its submodules (option B of its [installation guide](https://github.com/ElNiak/PANTHER/blob/production/INSTALL.md)). The first `panther run --config <file>` with a tester in the file builds the tester in a Docker image, which holds all these dependencies; that takes about 30 minutes.

[Ivy's own installation page](https://kenmcmil.github.io/ivy/install.html) installs the original Ivy, not this fork.


**Overview:** Integration with Microsoft's Ivy formal verification tool for protocol verification and specification-based testing. Panther-Ivy provides compositional specification-based testing where formal protocol models generate test traffic and verify implementation compliance.

**Complete Workflow Architecture:**

```mermaid
graph TB
    A[Experiment Configuration] --> B[Service Manager]
    B --> C[Protocol Model Compilation]
    C --> D[Ivy Test Generation]
    D --> E[Implementation Under Test]
    E --> F[Verification & Analysis]
    F --> G[Results & Reports]

    subgraph "Protocol Models"
        H[QUIC Stack Models]
        I[TLS Stack Models]
        J[Security Properties]
        K[Attack Models]
    end

    subgraph "Test Types"
        L[Server Tests]
        M[Client Tests]
        N[Security Tests]
        O[Conformance Tests]
    end

    C --> H
    C --> I
    C --> J
    C --> K
    D --> L
    D --> M
    D --> N
    D --> O
```

## Configuration Options

The Panther Ivy Tester accepts the following configuration parameters:

```yaml
services:
  ivy_client:
    implementation:
      name: "panther_ivy"
      type: "testers"
    protocol:
      name: "quic"
      version: "rfc9000"
      role: "client"                 # The tester's own role: this one tests a server
      target: "picoquic_server"      # The service that it tests
    test: "quic_server_test_stream"  # Ivy test name
    build_mode: ""                   # Z3 build mode (see Build Modes)
    timeout: 120                     # Timeout in seconds
    internal_iterations_per_test: 300  # Solver loop iterations
    use_system_models: false         # Attack model: does not work at present
    z3_source: "local"               # Z3 source: "local" or "pip"
    log_level_events: "DEBUG"        # Event logging level
    log_level_binary: "DEBUG"        # Binary logging level
```

These settings stand in the service itself, or in its `implementation` section, as in the shipped example files. A `config:` block is not read: PANTHER warns of an unknown field, and the settings in it have no effect.

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `name` | string | No | The service's key | Service name |
| `test` | string | Yes | - | Ivy test name to run |
| `build_mode` | string | No | `None` | Build mode for compilation (see Build Modes section) |
| `timeout` | integer | No | 120 | Per-test timeout in seconds, from 1 to 86400 (one day) |
| `internal_iterations_per_test` | integer | No | 300 | Internal solver loop iterations |
| `use_system_models` | boolean | No | false | Use the attack model's copy of the protocol. This does not work at present, so leave it `false`: nearly every test of the copy stops at the compile step (see `USAGE_EXAMPLES.md`) |
| `z3_source` | string | No | `"local"` | Z3 source: `"local"` (build from submodule) or `"pip"` |
| `log_level_events` | string | No | `"DEBUG"` | Log level for Ivy events |
| `log_level_binary` | string | No | `"DEBUG"` | Log level for Ivy binary |
| `optimization_level` | string | No | `None` | Optimization level (O0, O1, O2, O3) |

### Random Seed

The tester draws its random values, such as the order of its frames and the limits it announces, from one sequence that a seed starts. The seed is a parameter of the version, so a service sets it in its `version` block:

```yaml
services:
  ivy_client:
    implementation:
      name: "panther_ivy"
      type: "testers"
      test: "quic_server_test_stream"
    protocol:
      name: "quic"
      version: "rfc9000"
      role: "client"
      target: "picoquic_server"
    version:
      parameters:
        seed: 1234567   # from 1 to 2147483647
```

- **A number that is set** is given to the tester as it is. So is a seed that is not a whole number from 1 to 2147483647, but for a QUIC test PANTHER then logs a warning: the tester reads what is no number as 0, and every run with that seed repeats the same draws. A seed in the version's block of the tester's role (`client` or `server`) goes before the one in `parameters`.
- **0, the default**, means a new number for each run of a QUIC test. PANTHER picks it, passes it to the tester as `seed=` and logs it at INFO, so that you can set it later. `panther ivy test` and `panther ivy run-test` do the same when `--seed` is 0 or missing; they write the number on stderr, not among the results. A `command_override` gets no picked seed: write a `seed=` of your own there, because with none, or with `seed=0`, every run draws the same values.
- **MiniP** reads 0 as a seed like any other, so each of its runs starts from the same sequence. **BGP** has no seed in its version file: its tester then starts from its own default, 1, in each run, and gets a seed that you set.
- **A test that runs several times** (`iterations` of the test above 1) gives the tester another seed in each replay, for every protocol. Replay k gets the number that is set plus k - 1, and 1 comes after 2147483647; with 0 or no seed, each replay gets a new number. The log of the replay names its seed, and the `test_config.yaml` in its folder holds it, so running that file repeats the replay's draws. A seed that is not a whole number stays the same in all replays, with a warning.

A seed repeats the tester's random draws, not the whole run. The timing of the packets, the encryption keys and each new compile of the tester still differ, so a failure is easier to find again, but not certain to come back. Under Shadow, whose clock is simulated, set a seed to get the same draws again.

Both connections of `quic_server_test_0rtt` get the same seed. The `iterations` execution environment starts the command of a QUIC test several times, and each `seed=<number>` word of it counts up by one per iteration, whether the seed was set or picked: the first iteration gets the number as it is, iteration k that number plus k - 1, and 1 comes after 2147483647. A seed that is not all digits stays the same. The iteration log shows the seed of each one in its `Executing command:` line. To repeat one iteration alone, set that number. A replayed test counts a set seed up too, so with both settings most numbers of a QUIC test come back: iteration 1 of replay 2 gets the number of iteration 2 of replay 1, and 10 replays of 10 iterations use only 19 different seeds. Leave the seed unset to get different ones. The iterations of a MiniP or BGP test all repeat the seed of their replay: 10 replays of 10 iterations use 10 seeds, and with the seed unset each replay gets one new seed.

## Build Modes

PANTHER-Ivy supports multiple build modes for different optimization and debugging needs while preserving backward compatibility with Shadow Network Simulator.

### Available Build Modes

| Build Mode | Description | Use Case | C++ Flags | Z3 Build |
|------------|-------------|----------|-----------|----------|
| `""` (empty) | **Original method** (default) | Shadow Network Simulator compatibility | None (default C++11, shared libz3) | Legacy mk_make.py |
| `debug-asan` | Debug with AddressSanitizer | Memory debugging, development | `-O1 -g -fsanitize=address -fno-omit-frame-pointer -D_GLIBCXX_DEBUG` | CMake Debug + AddressSanitizer |
| `rel-lto` | Release with Link Time Optimization | Performance testing | `-O3 -flto -fuse-linker-plugin -g` | CMake Release + LTO |
| `release-static-pgo` | Release with PGO and static linking | Maximum performance | `-O3 -flto -fuse-linker-plugin -fprofile-use -march=native -static -s` | CMake Release + PGO + static |

### Configuration Examples

**Original Method (Shadow Compatible):**
```yaml
services:
  ivy_client:
    build_mode: ""  # or omit entirely
```

**Debug Mode:**
```yaml
services:
  ivy_client:
    build_mode: "debug-asan"
```

**High Performance Mode:**
```yaml
services:
  ivy_client:
    build_mode: "release-static-pgo"
```

### Environment Variable

An experiment takes the build mode from its configuration, never from your shell's `BUILD_MODE`. `panther ivy build`, `panther ivy compile` and `panther ivy test` take it from `--build-mode`. The variable counts when you run `build_submodules.py` or `ivyc` yourself, and when `panther ivy compile` or `panther ivy test` runs `ivyc` on this computer (`--target host`) without `--build-mode`:
```bash
export BUILD_MODE="rel-lto"
```

### Shadow Network Simulator Compatibility

The original method (empty `build_mode`) is preserved exactly as before to ensure Shadow Network Simulator continues to work without changes. This uses:
- Plain `make` with default C++11 standard
- Shared `libz3.so` library
- Legacy `mk_make.py` build system
- No additional compilation flags

## Supported Protocols

The Panther Ivy Tester has formal models for the following protocols, in `protocol-testing/`:

| Protocol | Folder | Available Models |
|----------|--------|------------------|
| QUIC | `quic/` | Connection establishment, packet processing, stream management |
| BGP | `bgp/` | Messages, state machine and routes of a BGP-4 speaker |
| MiniP | `minip/` | A small ping protocol for demonstrations, with one test of a server and one of a client |

The attack model in `apt/` adds an attacker to the models of QUIC and MiniP. The CoAP model in `coap/` is unfinished: its serializers are empty and it has no test. `mqtt/` holds a partial list of requirements, not a model; the head of the list says what it covers.


### QUIC


**Ivy Protocol Models:**

The Panther-Ivy system uses formal Ivy models that define packets and events. This is a shortened part of `quic_stack/quic_packet.ivy`:

```ivy
# Example: QUIC Packet Structure
object quic_packet = {
    type this = struct {
        ptype : quic_packet_type,
        pversion : version,
        dst_cid : cid,
        src_cid : cid,
        token : stream_data,
        seq_num : pkt_num,
        payload : frame.arr
    }
}

# Example: Packet Event
action packet_event(src:ip.endpoint,dst:ip.endpoint,pkt:quic_packet) = {}
```

**Protocol Layers Architecture:**

```
┌─────────────────────────────────────┐
│         Application Layer           │  <- quic_application.ivy
├─────────────────────────────────────┤
│         Security Layer              │  <- quic_security.ivy
├─────────────────────────────────────┤
│         Frame Layer                 │  <- quic_frame.ivy
├─────────────────────────────────────┤
│         Packet Layer                │  <- quic_packet.ivy
├─────────────────────────────────────┤
│         Protection Layer            │  <- quic_protection.ivy
├─────────────────────────────────────┤
│         Datagram Layer (UDP)        │  <- Network interface
└─────────────────────────────────────┘
```




**Integration with Implementations:**

The system uses **shim layers** to interface with real protocol implementations. This is a shortened part of `quic_shims/quic_shim.ivy`:

```ivy
# quic_shim.ivy - Interface between Ivy model and implementation
implement net.recv(host:endpoint_id, s:net.socket, src:ip.endpoint, pkts:prot.arr) {
    if host = endpoint_id.server {
        call server.behavior(host,s,src,pkts);
    } else if host = endpoint_id.client | host = endpoint_id.client_alt {
        call client.behavior(host,s,src,pkts);
    }
}
```

**Test Result Analysis:**

Test outputs include:
- **Trace**: the events that the tester generated (`>`), and those that it received or noted (`<`), in `stdout.log`
- **Violation**: the requirement that failed, as an `assertion_failed` or `assumption_failed` line in the trace. The tester stops at the first one, except in its final checks. A failed check on what the tester itself generates also prints `assumption_failed`; when there is no other failure, PANTHER calls the run inconclusive
- **Verdict**: PANTHER's reading of the trace, for example `NON_COMPLIANT`
- **Compile logs**: the output of the Ivy compiler, in `compile/`
- **Metrics**: how many actions the tester generated, and how long its container ran

Only `NO_VIOLATION_FOUND` is a pass:

| Verdict | Meaning |
|---------|---------|
| `NO_VIOLATION_FOUND` | The test ran to its end and no check failed. This is no proof that the implementation is right |
| `NON_COMPLIANT` | A check on a received message, or a final check, failed. Read "Known Limits" before you report it |
| `INCONCLUSIVE` | The run did not test the implementation: it was cut off, the tester stopped on a limit of its own, or the test found that it could not judge. The detail names the reason |
| `TESTER_CRASH` | The tester died |
| `IUT_CRASH` | The connection was reset or refused, or timed out, and the output shows nothing else |

The `artifacts/` folder of a QUIC tester can hold TLS secrets: the session ticket with its resumption secret, and the key log. Look at it before you share the output of a run.


**Available Test Categories:**

| Test Category | Purpose | Example Tests |
|---------------|---------|---------------|
| **Server Tests** | Test server-side protocol behavior | `quic_server_test_stream`, `quic_server_test_handshake_done_error` |
| **Client Tests** | Test client-side protocol behavior | `quic_client_test_max`, `quic_client_test_0rtt` |
| **Security Tests** | Test security properties and attack resistance | `quic_server_test_ncid_quant_vulne` |
| **Conformance Tests** | Test RFC compliance | `quic_server_test_version_negociation`, `quic_client_test_retry` |
| **Error Handling** | Test error conditions and recovery | `quic_server_test_newcoid_rtp_error`, `quic_server_test_tp_acticoid_error` |

37 tests of the standard QUIC model send something forbidden and expect the peer to close the connection with an error. Each names that error in one line, `after expected_error(...)`. A pass says that the peer closed with the named error or with a general one, PROTOCOL_VIOLATION or INTERNAL_ERROR; it does not say why the peer closed. Any other error is `NON_COMPLIANT`, and so is a test that ends without such a close; a run that the `timeout` ends first is inconclusive. That is how most of those we tried end against a peer that overlooks the violation and goes on, with 300 `internal_iterations_per_test` and a `timeout` of 120 seconds: only a run that gets through its iterations in time reaches the final check. Give fewer iterations or more time to find such a peer. A close by the application never counts as the named error. Two of the tests have a weaker final check: `quic_server_test_newconnectionid_error` also accepts a server that sends data and goes on, and `quic_server_test_token_error` passes every run in which the server does not close. 10 of the 37 tests, these two among them, cannot find their error yet: their tester sends nothing forbidden or provokes another error. Two of them call a peer `NON_COMPLIANT` that rightly closes with FRAME_ENCODING_ERROR: `quic_server_test_newcoid_zero_error` and `quic_server_test_newconnectionid_error`. Each of the 10 says so after `NOT USABLE YET` at its start.

`quic_server_test_tp_limit_acticoid_error` and `quic_client_test_tp_limit_acticoid_error` give a peer more connection IDs than its `active_connection_id_limit` allows (2 when it announced none). An error before that is `NON_COMPLIANT`. A missing error is so too, but only once the peer has acknowledged the packets with more IDs than it takes; a run that ends before that is inconclusive. For an error the tester counts the IDs that it sent, not those that arrived, so a close that comes a little too early can still pass. So can one that comes too late: from a peer that took more IDs than it allows, acknowledged them, and closed with the named error only at a later one. A right peer can still be `NON_COMPLIANT` in two cases, when the run ends too early. In the first, it retires an ID and so has room for one more, its packet with that news is lost, it acknowledges the next ID, and the run ends before the tester knows of the room. In the second, it acknowledges the last of the IDs in one packet and closes in the next one, and the run ends between the two. Both cases are reasoned: the first did not show in 60 runs, and the second was not run. When the client chose a connection ID of length zero for itself, every run of the client's test in which it closes with no error is inconclusive: the model then lets neither side give new ones.

`quic_server_test_max_limit_error` and `quic_client_test_limit_max_error` open the first bidirectional stream beyond the number that the peer allows, and expect STREAM_LIMIT_ERROR. An error before that is `NON_COMPLIANT`. A missing error is so too, but only once the peer has acknowledged a packet with that stream; a run that ends before that is inconclusive. So is every run against a peer that allows 16384 streams or more and closes with no error: the model has no number for a stream beyond that limit. A right peer can still be `NON_COMPLIANT` in three cases. In the first, it raises its limit, its packet with MAX_STREAMS is lost, it acknowledges the stream that the tester opens beyond the old limit, and the run ends before the tester has the new one. In the second, it allows no data on such a stream. The tester sends one byte on it, so the peer may rightly close with FLOW_CONTROL_ERROR in place of STREAM_LIMIT_ERROR. Both were seen in runs. In the third, it acknowledges the stream in one packet and closes in the next one, and the run ends between the two. This case is reasoned and was not run.

`quic_server_test_retry_reuse_key` sends a stored address token to a server from two clients. A pass says that the server answered both clients, not that it took the token; the result is inconclusive when there is no stored token, when the server answers with a Retry, or when a client gets no full answer. Give this test a `timeout` of at least 200 seconds.

`quic_server_test_ncid_quant_vulne` also names an error, but the server need not report it. The tester sends one connection ID again and again, each time with another sequence number. A server may close for it with PROTOCOL_VIOLATION or INTERNAL_ERROR from the second of these frames on, or with CONNECTION_ID_LIMIT_ERROR once the tester made more connection IDs than the server's `active_connection_id_limit` allows (2 when it announced none). It may also go on, and then it has to send data. All of these pass. Any other error, and one of these before its time, is `NON_COMPLIANT`. The tester counts the frames that it made, not those that arrived, so a close that comes too early can still pass when many are on their way.

With the standard QUIC model, `quic_server_test_0rtt` makes two connections to the same running server. The first, `quic_server_test_0rtt_stream`, gets a session ticket; the second uses it to send a request as early data. One `timeout` covers both, and the result of a run that it ends says which connection was running, unless the second one had already printed its result. A pass says that the server accepted the early data, finished the handshake and sent data, and lowered none of the seven limits that a client remembers: a limit that the server leaves out counts with its default, which is 2 for `active_connection_id_limit` and 0 for the others. A limit on streams above 4,294,967,295 counts as that number, so a server that lowers one and stays at or above it passes. It does not say that the server answered the early request. A request that the server resets is not waited for, but at least one must be answered. Its result is inconclusive, and names the cause, when the run cannot test the server: for example, when there is no usable session ticket, when the server refuses the early data, when it resets every request, or when it closes a connection before it has confirmed the handshake and answered every request. Such a close ends the run at once, and when it was the first connection's, the second is not made; a close with an error of QUIC is still `NON_COMPLIANT`. The test refuses the Shadow network environment. This refusal comes when the run sets up its services; validating the configuration does not show it. The test compiles two testers, so it needs a longer `steps.wait` than an ordinary test: 900 seconds is an estimate, not a measurement, where most shipped QUIC examples wait 540 seconds or less.

`quic_client_test_0rtt` tests the early data of a client. A run makes one connection, so the client must already hold a session ticket, from an earlier connection to a tester that gave the same limits. The client may send any number of early-data packets, and their stream data must keep within the limits that it remembers. A pass says that the client sent early data within those limits, finished the handshake, and broke no checked rule until its requests were answered or it closed the connection without an error. A close by the application counts as one without an error, whatever its code, because that code is the application's own. This also holds when the application closes before the client has read HANDSHAKE_DONE: the client then sends the close in a Handshake packet as well, and should give it the code APPLICATION_ERROR. In an Initial or Handshake packet that code counts as the application's close. An answer counts once the packet with its end went out, so a pass does not say that the client read it. The test ends at the first moment at which no request that the tester has read waits for an answer, so it can cut off a client that sends another one after a pause, and a request whose packets were lost. A request that the client cancels is not waited for. The result is inconclusive, and names the cause, when the run shows nothing about the client's early data: for example, when the client sends no request as early data, as in the connection that only fetches the ticket, when it closes before the handshake is finished, or when it cancels every request and stays connected until the `timeout`.

`quic_client_test_0rtt_invalid` is the same test with a tester that breaks the standard on purpose: it accepts early data and then gives lower limits than the client remembers, 4000 bytes and 100 streams instead of 5000 and 200. The client's session ticket must come from `quic_client_test_0rtt`; with one from this test nothing is lowered. A pass says that early data arrived and that the client then closed the connection with TRANSPORT_PARAMETER_ERROR, PROTOCOL_VIOLATION or INTERNAL_ERROR; it does not say why the client closed. The standard names no reaction, so a client that goes on, closes without an error or closes with another error makes the result inconclusive. Early data beyond the limits that the client remembers is `NON_COMPLIANT`.

### Known Limits

A `NON_COMPLIANT` of the tests below can hit a correct peer, and a pass can say less than it seems to.

**QUIC**

- `quic_client_test_double_tp_error` and `quic_server_test_double_tp_error` report `NON_COMPLIANT` for a peer that ignores a duplicate transport parameter and ends normally. RFC 9000 (section 7.4) only says that it SHOULD treat the duplicate as an error.
- Eleven of the error tests, those that send a forbidden frame during the connection, report `NON_COMPLIANT` when the peer closes normally before that frame was sent. Check in the trace that the frame was sent.

**BGP**

- The tests can judge only a peer that announces no routes. These correct UPDATE messages can end in a false violation: any UPDATE after the first one, a prefix that is not a /24, routes with different ORIGIN values, an AS_PATH of 3 or more ASes, and MED and LOCAL_PREF together. The tester cannot decode, and can stop at, an UPDATE that only withdraws routes, an End-of-RIB, an AS_PATH of 2 ASes, MED or LOCAL_PREF alone, and an attribute that it does not know, such as COMMUNITY.
- The tester's own announcements name the router's address as the next hop, so a correct router ignores the routes (RFC 4271, section 6.3). A pass of `bgp_speaker_test_update_announce`, `_replace` or `_withdraw` does not show that a route was installed, replaced or removed.
- `bgp_speaker_test_accept`, `_update`, `_update_announce`, `_update_replace`, `_update_withdraw` and `_update_malformed` report `NON_COMPLIANT` when the peer closes with a Cease, which RFC 4271 (section 6.7) always allows.
- The five `bgp_speaker_test_update*` tests also report it when the tester did not get to send its own UPDATE before the test ended, for example on a slow machine.
- `bgp_speaker_test_collision` cannot pass: its final check asks for a second connection that the tester never opens.
- `bgp_speaker_test_collision` and `bgp_speaker_test_error` send UPDATE messages with values drawn at random, some of them malformed, and the first also sends NOTIFICATION messages without a cause. Both blame a peer that answers with UPDATE Message Error.
- `bgp_speaker_test_fsm_events` checks only that the session came up. Its two events, ManualStop and the expiry of the ConnectRetryTimer, change the model alone and send nothing. After ManualStop the tester may send a second OPEN on the same connection, and a peer that answers with Finite State Machine Error is blamed.
- Of two messages in one TCP segment the tester reads only the first. A message split over two segments can stop it.

**MiniP**

- Both tests also pass when the peer never answers.

**The verifier (`ivy_check`)**

- In `r(X) := exists V0. ...`, a bound variable called `V0`, `V1` and so on can be taken for an index of the assignment, and a false statement can then be proved. Give bound variables other names.
- Do not call the variables of an assignment `V0`, `V1` and so on either: after `p(V1).f := *`, a true statement may not be proved, or the check may not end.
- After an assignment to a field that repeats a variable, such as `p(X).f(X) := ...` or `p(X).f(X) := *`, the check of a false claim may not end.
- `p(i).f := x`, where the field `f` has a type with variants and `x` is of one of the variants, stops with a sort error. Assign a value of the parent type instead.

## Usage Examples

### QUIC Protocol Verification

**Example Test Execution:**

```yaml
# Experiment configuration excerpt
services:
  picoquic_server:
    implementation:
      name: "picoquic"
      type: "iut"
    protocol:
      name: "quic"
      role: "server"

  ivy_client:
    implementation:
      name: "panther_ivy"
      type: "testers"
      test: "quic_server_test_stream"
    protocol:
      name: "quic"
      role: "client"
      target: "picoquic_server"
```

This configuration creates a test where:
1. Picoquic runs as a QUIC server
2. Ivy acts as a formal client tester
3. The `quic_server_test_stream` test generates client traffic to test the server's stream handling
4. Results verify server compliance with QUIC specifications


## Command Generation

The arguments of a compiled Ivy test come from one template, `templates/<protocol>/<role>_command.jinja`. The role in the file's name is the opposite of the tester's own: a tester with role `client` uses `server_command.jinja`, and one with role `server` uses `client_command.jinja`.

The template receives the values of the version configuration (`version_configs/<protocol>/`), first `parameters`, then the block of the tester's role, which wins. The plugin adds values of its own, such as the name of the test and, for QUIC, a new seed when none is set or it is 0. For QUIC and a tester with role `server`, the template gives a line such as:

```
seed=618994600 the_cid=1 server_port=4443 iversion=1 server_addr=@{ivy_server:ip:decimal}
```

The arguments hold no redirection. The network environment keeps what the tester prints in `stdout.log` and `stderr.log` of the service's log folder, and the verdict is read from there.

- **Addresses**: a text such as `@{ivy_server:ip:decimal}` is a placeholder. The network environment replaces it with the service's address.
- **Checks**: a line that holds an argument without a value, unbalanced braces or a malformed placeholder is refused with an error.
- **Quoting**: the templates write the values as they are and do not quote them.

To add or remove an argument, edit the template.

## Files to Handle with Care

- **Test keys**: the private keys and certificates in `protocol-testing/quic/` and `protocol-testing/apt/` are public test keys. Never use them elsewhere.
- **Records of the Claude Code plugin**: with `panther-ivy-plugin`, whole prompts, answers and tool output are kept in `protocol-testing/<protocol>/.panther-ivy/`. Git does not ignore four of its folders (`determinations/`, `tickets/`, `efforts/` and `preserved/`). Look at them before you commit.
- **Library versions**: the TLS library is maintained in `ivy/include/1.7` only, which every shipped model uses. The copies in `1.7-old` and `1.8` lack its later repairs.

## Licence

The code and the models are under the MIT licence (`license.txt`). The texts of standards in `protocol-testing/` and the header `ivy/include/picotls.h` keep their own terms: see `THIRD_PARTY_NOTICES.md`.
