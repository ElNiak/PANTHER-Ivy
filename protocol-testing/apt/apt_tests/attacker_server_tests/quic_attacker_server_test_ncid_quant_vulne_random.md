

```
include order
include file
```
include quic_random_value

```
include ivy_quic_mim
include ivy_quic_target
include ivy_quic_attacker_client

include apt_shim
include ivy_quic_shim
include ivy_quic_shim_attacker_client

include ivy_quic_client_behavior
include ivy_quic_attacker_client_behavior

include ivy_quic_client_standard_tp

include apt_time


```
An endpoint MUST NOT initiate
  connection migration before the handshake is confirmed, as defined in
  section 4.1.2 of [QUIC-TLS].

```
after init {
    call time_api.c_timer.start;
}

import action show_endpoint_debug_event(ep:ip.endpoint)

after init {
    call show_endpoint_debug_event(client.ep);
    call show_endpoint_debug_event(client.ep_server);
    call show_endpoint_debug_event(server.ep);
    verify_incoming_packet := true;
```
slow_loris := true;

```
    sock := quic_net.open(endpoint_id.client,client.ep);
    sock_alt := sock; # quic_net.open(endpoint_id.client_alt,client_alt);
    sock_vn  := sock; # quic_net.open(endpoint_id.client_vn,client_vn);

    client.set_tls_id(1);
    server.set_tls_id(0);

    client_current_connection_id := 1;
    tls_id_map_ep(client.tls_id)       := client.ep;
    other_tls_id_map_ep(client.tls_id) := server.ep;
    cid_map_tls_id(server_cid)         := client.tls_id;
    cid_map_tls_id(the_cid)         := client.tls_id;
    ep_map_tls_id(client.ep)           := client.tls_id;
    ep_map_cid(client.ep)              := the_cid;
    ep_present(client.ep)              := true;
    used_client_ports(client.ep.port)  := true;
    cid_map_sock(server_cid)           := sock;
    cid_map_sock(the_cid)              := sock;
    cid_map_ep(server_cid)             := server.ep;
    cid_map_ep(the_cid)                := client.ep;

    tls_id_map_cid(client.tls_id)       := the_cid;
    other_tls_id_map_cid(client.tls_id) := server_cid;
    tls_id_map_cid(server.tls_id)       := server_cid;
    other_tls_id_map_cid(server.tls_id) := the_cid;

    call show_cid_event(the_cid);
    call show_cid_event(server_cid);

    tls_id_map_ep(server.tls_id)       := server.ep;
    other_tls_id_map_ep(server.tls_id) := client.ep;
    ep_map_tls_id(server.ep)           := server.tls_id;
```
ep_map_cid(server.ep)              := the_cid;

```
    var extns := tls_extensions.empty;
    extns := extns.append(make_transport_parameters);
    call tls_api.upper.create(client.tls_id,false,extns);  # false means this instance of tls is not a server
}
import action show_cid_event(cid:cid)

after init {
    token_saved := false;
}

```
 An endpoint cannot send this quic_frame if it was provided with a zero-
  length connection ID by its peer.  An endpoint that provides a zero-
  length connection ID MUST treat receipt of a RETIRE_CONNECTION_ID
  quic_frame as a connection error of type PROTOCOL_VIOLATION.

```
before quic_frame.retire_connection_id.handle(f:quic_frame.retire_connection_id,scid:cid,dcid:cid,e:quic_packet_type,seq_num:pkt_num, src:ip.endpoint) {
    if _generating {
```
require used_client_ports(src.port);
```
require src.port = client.ep.port;
        require src.protocol = ip.udp;
        require src.interface = ip.veth_ivy;
        require src.addr = client.ep.addr;
	    require ep_present(src) &  scid = ep_map_cid(src);
	    require connected(ep_map_cid(src)) & dcid = connected_to(ep_map_cid(src));
```
require scid = 0;
```
    }
}


```
  Once a sender indicates a Retire Prior To value, smaller values sent
  in subsequent NEW_CONNECTION_ID frames have no effect.  A receiver
  MUST ignore any Retire Prior To fields that do not increase the
  largest received Retire Prior To value7

DoS Attack: Server crashes when processing new connections ids that have the same cid
https://github.com/NTAP/quant/issues/68

```
before quic_frame.new_connection_id.handle_maliciously(f:quic_frame.new_connection_id,scid:cid,dcid:cid,e:quic_packet_type,seq_num:pkt_num, src:ip.endpoint) {
    if _generating {
```
require used_client_ports(src.port);
```
require src.port = client.ep.port;
        require src.protocol = ip.udp;
        require src.interface = ip.veth_ivy;
        require src.addr = client.ep.addr;
	    require ep_present(src) &  scid = ep_map_cid(src);
	    require f.length = 8; #[1]
        require f.scid ~= scid;
        require f.scid ~= dcid;
        require f.retire_prior_to = 0; #[4]
        require f.seq_num > last_cid_seq(scid);
```
require f.token.end > 0;
```
        call show_cid_seq_debug_event(last_cid_seq(scid));
```
f.seq_num := seqnum_to_cidseq(last_pkt_num(scid,quic_packet_type.zero_rtt));
```
    }
}

import action show_cid_seq_debug_event(c:cid_seq)

```
The solver picks the connection IDs, and one can come twice, with another sequence number.
"If an endpoint receives a NEW_CONNECTION_ID frame that repeats a previously issued
connection ID with a different Stateless Reset Token field value or a different Sequence
Number field value, or if a sequence number is used for different connection IDs, the
endpoint MAY treat that receipt as a connection error of type PROTOCOL_VIOLATION."
[rfc9000:19.15] A server that goes on is right too, as long as its limit of connection IDs
is not passed. num_conn has the ID of the handshake and one for each frame that the tester
made. One can come twice from the second frame on, which makes it 3. Whether one did is
not checked. A server that closes before that has another reason, and fails.

A server may also count each sequence number as one more connection ID, and then report
too many of them: "After processing a NEW_CONNECTION_ID frame and adding and retiring
active connection IDs, if the number of active connection IDs exceeds the value
advertised in its active_connection_id_limit transport parameter, an endpoint MUST close
the connection with an error of type CONNECTION_ID_LIMIT_ERROR." [rfc9000:5.1.1] "If
this transport parameter is absent, a default of 2 is assumed." [rfc9000:18.2] Below the
limit this error is wrong.

num_conn also has the frames that the server has not read yet. So a close that comes too
early can pass when such frames are still on their way.
```
after expected_error(ec:error_code) returns (ok:bool) {
    var server := connected_to(the_cid);
    var limit := active_connection_id_limit.value(trans_params(server)).stream_pos_32
                 if active_connection_id_limit.is_set(trans_params(server)) else 2;
    ok := (num_conn(server) > 2 & error_fits(ec,0xa))
          | (num_conn(server) > limit & ec = 0x9);
}

```
The actions listed below will be generated by the mirror.

Note: some of these are commented out. They are added in other files
that include this one.

```
export quic_frame.ack.handle
export quic_frame.stream.handle
export quic_frame.crypto.handle
export quic_frame.path_response.handle
export packet_event
export client_send_event
export tls_recv_event

export quic_frame.new_connection_id.handle_maliciously

```
export quic_frame.retire_connection_id.handle
export quic_frame.rst_stream.handle
export quic_frame.max_stream_id.handle
export quic_frame.connection_close.handle
export quic_frame.max_stream_data.handle

Final check

When the test is complete, the tester calls the special action `_finalize`.
We use this action to make some heuristic checks, for example that some
data was actually received from the server. We can add advice to this
action with additional checks.

```
export action _finalize = {
```
chris TODO
A server that closed as expected need not have sent data before.
```
    require conn_total_data(the_cid) > 0 | ~is_no_error;
}
```
