
The Retry packet of this test has no token: "A client MUST discard a Retry packet with a
zero-length Retry Token field." [rfc9000:17.2.5.2] A client that discards it repeats its
Initial packet, and the test goes on as if there had been no Retry packet. A client that
answers it fails.

```
include order
include quic_infer
include file
include ivy_quic_shim_server
include quic_locale
include ivy_quic_server_behavior

```
HACK: we fix the initial client transport parameters here
```
after init {
    retry_client_test := true;
    client_initial_rcid := 0x5;
}

action make_transport_parameters returns (tp:quic_transport_parameters) = {
    var imsdbl : initial_max_stream_data_bidi_local;
    imsdbl.stream_pos_32 := max_stream_data;
    var imd : initial_max_data;
    imd.stream_pos_32 := random_stream_pos(0,0xFFFFFFF);
    var it : max_idle_timeout;
    it.seconds_16 := random_microsecs(0,0xFFFFFFF);
    var imsdbr : initial_max_stream_data_bidi_remote;
    imsdbr.stream_pos_32 := max_stream_data;
    var imsdu : initial_max_stream_data_uni;
    imsdu.stream_pos_32 := random_stream_pos(1,0xFFFFFFF);

    tp.transport_parameters := tp.transport_parameters.append(imsdbl);
    tp.transport_parameters := tp.transport_parameters.append(imd);
    tp.transport_parameters := tp.transport_parameters.append(it);
    tp.transport_parameters := tp.transport_parameters.append(imsdbr);
    tp.transport_parameters := tp.transport_parameters.append(imsdu);
```
TEMPORARY: a missing numeric parameter should be treated as zero,
but some clients don't handle this correctly, so we put all parameters in.
Remove the following to test this client behavior.
```
    var imsib : initial_max_stream_id_bidi;
    imsib.stream_id_16 := initial_max_streams_bidi;
    tp.transport_parameters := tp.transport_parameters.append(imsib);

    var icid : initial_source_connection_id; #update v29
    icid.scid := the_cid; #client_initial_scid; #the_cid
    tp.transport_parameters := tp.transport_parameters.append(icid);

    var odci : original_destination_connection_id; #update v29
    odci.dcid := client_initial_dcid ;# the_cid; # client_initial_dcid;
    tp.transport_parameters := tp.transport_parameters.append(odci);

```
No retry_source_connection_id: a client that discarded the Retry packet has to refuse
it. "An endpoint MUST treat the following as a connection error of type
TRANSPORT_PARAMETER_ERROR or PROTOCOL_VIOLATION: * absence of the
retry_source_connection_id transport parameter from the server after receiving a Retry
packet, * presence of the retry_source_connection_id transport parameter when no Retry
packet was received, or * a mismatch between values received from a peer in these
transport parameters and the value sent in the corresponding Destination or Source
Connection ID fields of Initial packets." [rfc9000:7.3]
```
}

```

Restrict generation to packets from the designated client endpoints
to the server endpoint.

```
before packet_event(src:ip.endpoint,dst:ip.endpoint,pkt:quic_packet) {
    if _generating {
        require pkt.ptype = quic_packet_type.initial -> retry_response(client_initial_rcid); # retry_response retry_sent &
        require client.ep.addr ~= 0;  # must have a client address to send to
        require src = server.ep;
        require dst = client.ep;

        require pkt.token.end = 0; # [1]
        require connected(pkt.src_cid);
    	require pkt.long -> pkt.pversion = initial_version;  #version 29
	    call show_version(initial_version);
    }
    else {
	    require pkt.long -> (pkt.pversion = initial_version | pkt.pversion = 0xfaceb002);
	    if pkt.long {
	    	initial_version := pkt.pversion;
	    };

        if ~retry_sent(client_initial_rcid) {
            conn_requested(src,dst,pkt.src_cid) := false;
            conn_requested(src,dst,pkt.dst_cid) := false;

            conn_seen(pkt.src_cid) := false;
            conn_seen(pkt.dst_cid) := false;

            connected(pkt.src_cid) :=  false;
            connected(pkt.dst_cid) :=  false;
        } else {
```
Only a client that did not discard the Retry packet sends to its identifier: "A
client sets the Destination Connection ID field of this Initial packet to the
value from the Source Connection ID field in the Retry packet." [rfc9000:17.2.5.2]
```
            require pkt.long -> pkt.dst_cid ~= client_initial_rcid;
        };

	    call show_version(initial_version);
    }
}

before packet_event_retry(src:ip.endpoint,dst:ip.endpoint,pkt:quic_packet_retry) {
    if _generating {
        call show_version_retry(initial_version);
```
require initial_version ~= 0x00000001;
```
        require ~retry_sent(client_initial_rcid);
```
The client's first Initial packet has come. It gives the identifiers used below.
```
        require tp_client_set;
        require client.ep.addr ~= 0;  # must have a client address to send to
        require src = server.ep;
        require dst = client.ep;
```
require pkt.dst_cid = client_initial_scid;
```
        pkt.dst_cid := client_initial_scid;
```
require pkt.src_cid = 0x5;
```
        pkt.src_cid := client_initial_rcid;
        require pkt.pversion = initial_version;
```
require pkt.token.end = 0; # [1] todo
```
        require pkt.token.end = 0;

        call show_token_retry(pkt.token);

        var rt := prot.retry_integrity_tag(client_initial_dcil,client_initial_dcid,
                                           initial_version,
                                           client_initial_scil,client_initial_scid,
                                           0x8,pkt.src_cid,
                                           pkt.token,
                                           last_pkt_num(pkt.dst_cid,quic_packet_type.initial),
                                           0xF6,false);

        call show_iretryb(rt);
        pkt.integrity_token := bytes_to_itoken(rt); # [1]
        call show_iretry(pkt.integrity_token);
```
require pkt.integrity_token.end = 1; #16 = oveflow
```
        retry_sent(client_initial_rcid) := true;
        zero_length_token := true;
```
The next Initial packet gives the keys, also when it goes to the client's own first
identifier. While the mark is set, only one to the Retry packet's identifier does.
```
        retry_client_test := false;
    }
}

import action show_version_retry(v:version)
import action show_token_retry(v:stream_data)

```
The actions listed below will be generated by the mirror.

Note: some of these are commented out. They are added in other files
that include this one.

```
export frame.ack.handle
export frame.stream.handle
export frame.crypto.handle
export frame.path_response.handle
export frame.handshake_done.handle
export packet_event
export packet_event_retry
export client_send_event
export tls_recv_event
```
export frame.new_connection_id.handle
export frame.retire_connection_id.handle
export frame.rst_stream.handle
export frame.max_stream_id.handle
export frame.connection_close.handle
export frame.max_stream_data.handle


Final check

When the test is complete, the tester calls the special action `_finalize`.
We use this action to make some heuristic checks, for example that some
data was actually received from the server. We can add advice to this
action with additional checks.

A run without the Retry packet shows nothing about the client, whatever it did.

```
action say_no_retry_packet_was_sent = {
    <<<
    __ivy_out << "test_inconclusive(the tester sent no Retry packet)" << std::endl;
    >>>
}

export action _finalize = {
```
chris TODO
```
    if ~retry_sent(client_initial_rcid) {
        call say_no_retry_packet_was_sent
    } else {
        require conn_total_data(the_cid) > 0;
    }
}
```
