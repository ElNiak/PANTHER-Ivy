
```
include order
include quic_infer
include file
include ivy_quic_shim_server
include quic_locale
include ivy_quic_server_behavior

```

We fix the initial transport parameters here. TODO: In principle these
parameters should be selected randomly by some event.


```
include ivy_quic_server_standard_tp


```

We fix the initial transport parameters here. TODO: In principle these
parameters should be selected randomly by some event.


This test provokes FRAME_ENCODING_ERROR.

```
after expected_error(ec:error_code) returns (ok:bool) { ok := error_fits(ec,0x7) }

```
Generate connection_close frames only for the client.

```
before frame.connection_close.handle(f:frame.connection_close,scid:cid,dcid:cid) {
    if _generating {
        require client.ep.addr ~= 0;
        require scid = the_cid;
    }
}

```
Generate connection_close frames only for the client.

```
before frame.application_close.handle(f:frame.application_close,scid:cid,dcid:cid) {
    if _generating {
        require client.ep.addr ~= 0;
        require scid = the_cid;
    }
}


before frame.unknown_frame.handle(f:frame.unknown_frame,scid:cid,dcid:cid) {
    if _generating {
        require client.ep.addr ~= 0;
        require scid = the_cid;
    }
}

export frame.ack.handle
export frame.stream.handle
export frame.crypto.handle
export frame.path_response.handle
export frame.handshake_done.handle
export packet_event
export client_send_event
export tls_recv_event
```
export frame.new_connection_id.handle
export frame.retire_connection_id.handle
export frame.rst_stream.handle
export frame.max_stream_id.handle
export frame.connection_close.handle
export frame.max_stream_data.handle

  An endpoint MUST treat the receipt of a frame of unknown type as a
  connection error of type FRAME_ENCODING_ERROR.

```
export frame.unknown_frame.handle
attribute frame.unknown_frame.handle.weight = "5"

```
TODO connection close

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
    require ~is_no_error;
}
```
