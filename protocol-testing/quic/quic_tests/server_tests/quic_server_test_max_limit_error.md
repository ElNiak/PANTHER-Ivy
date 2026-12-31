
```
include order
include quic_infer
include file
include ivy_quic_shim_client
include quic_locale
include ivy_quic_client_behavior

```

We fix the initial transport parameters here. TODO: In principle these
parameters should be selected randomly by some event.


```
include ivy_quic_client_standard_tp

after init {
    sock := net.open(endpoint_id.client,client.ep);
    sock_alt := net.open(endpoint_id.client_alt,client_alt);
    sock_vn := sock; # net.open(endpoint_id.client_vn,client_vn);
    client.set_tls_id(0);
    second_client.set_tls_id(0); # TODO to avoid error
    server.set_tls_id(1);
    var extns := tls_extensions.empty;
    extns := extns.append(make_transport_parameters);
    call tls_api.upper.create(0,false,extns);  # false means this instance of tls is not a server
}

```
The protocol specification describes all the events occurring the
system at all protocol layers. When constructing the test mirror,
however, we need to generate only events that are outputs of the
environment. Ivy doesn't have any built-in mechanism to do this,
so we have to add a constraint to every generated action.

We also add other pre-conditions to the actions to try to restrict
them to relevant parameter values.

To restrict the generated events, we use the built-in predicate
"_generating" that is true if this is a generated event.

```
include ivy_quic_stream_beyond_the_peers_limit

```
This test provokes STREAM_LIMIT_ERROR. Before the stream beyond the limit it is wrong.

```
after expected_error(ec:error_code) returns (ok:bool) { ok := error_fits(ec,0x4) & opened_a_stream_beyond }

before frame.connection_close.handle(f:frame.connection_close,scid:cid,dcid:cid) {
    if _generating {
        require scid = the_cid;
    }
}

```
Generate application_close frames only for the environment process(es).

```
before frame.application_close.handle(f:frame.application_close,scid:cid,dcid:cid) {
    if _generating {
        require scid = the_cid;
    }
}
export frame.ack.handle
export frame.stream.handle
export frame.crypto.handle
export frame.path_response.handle
export packet_event
export tls_recv_event

```
export frame.streams_blocked.handle
export frame.new_connection_id.handle
export frame.retire_connection_id.handle
export frame.rst_stream.handle
export frame.max_stream_id.handle
export frame.connection_close.handle
export frame.max_streams.handle

Final check

When the test is complete, the tester calls the special action `_finalize`.
We use this action to make some heuristic checks, for example that some
data was actually received from the server. We can add advice to this
action with additional checks.

```
export action _finalize = {
```
chris TODO
Only the expected close leaves an error behind: any other one has failed.
```
    require ~is_no_error | ~peer_read_the_stream_beyond;
    call say_when_no_stream_was_beyond
}
```
