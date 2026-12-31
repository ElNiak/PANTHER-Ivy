
```
include apt_endpoint

object endpoint = {
    ...

    object client_endpoint = {
        ...

        module client_quic(address:ip.addr,port:ip.port) = {
```
variant this of client_endpoint = struct { }
```
            individual ep        : ip.endpoint
            individual tls_id    : tls_api.id
            individual enc_level : quic_packet_type
            individual lost_pkt_num : pkt_num

            after init {
                enc_level := quic_packet_type.initial;
                ep.protocol := ip.udp;
                ep.addr := address;
                ep.port := port;
                if ep.addr = 0x7f000001 | is_mim { # TODO is_mim not used
                    ep.interface := ip.lo;
                } else {
                    ep.interface := ip.ivy;
                }
            }

            action set_ep(e:ip.endpoint) = {
                ep := e;
            }

            action set_tls_id(e:tls_api.id) = {
                tls_id := e;
            }

            action behavior(host:endpoint_id, s:quic_net.socket, src:ip.endpoint, pkts:net_prot.arr) = {
                var idx := pkts.begin;
                var past_data : stream_data := stream_data.empty;
                while idx < pkts.end {
                    var ppkt := pkts.value(idx);
                    var h := net_prot.get_header_info(ppkt,false);
                    var header := ppkt.value(0);
                    var hdr_type : type_bits := bfe[0][6](ppkt.value(0));
                    var tt := bvand(hdr_type,0x30);
                    var is_long : bool := bvand(0x80,header) ~= 0;
                    var dst    := socket_endpoint(host,s);#dst_tls_id(dst); # todo multiple

                    var tls_id := src_tls_id(dst); #src_tls_id(dst); # todo multiple
```
if is_long & ~conn_seen(h.scid) & conn_requested(dst,src,h.dcid) { # & conn_requested(dst,src,h.scid)
    cid_map_tls_id(h.scid)      := server.tls_id;
    cid_map_ep(h.scid)          := src;
    cid_map_sock(h.scid)        := s;
    call show_update_(h.scid,server.tls_id,src);
    # cid_map_ep(dcid)          := dst;
};


```
                    var version := ppkt.segment(1,1+4);
                    var bversion := bytes_to_version(version);

                    var ptype : byte := bvand(0x30,header);

                    if (bversion = 0 & is_long) | version_not_found(src) {
```
for server test, for version_negociation
1000 0000 == version_negociation
```
                        past_data := past_data.extend(ppkt);
                        call tls_client_version_response(src,dst,past_data);
                    }
                    else if (tt = 0x30 & is_long) & ~(bversion = 0)  {
```
for server test, Retry packet
```
                        call tls_client_retry_response(src,dst,ppkt);
                    }
```
else if is_pad { #is_pad | is_rand_pad
    call padding_packet_event(src,dst,ppkt); # For quic-go and quand  client
}
```
                    else {
                        var rnum := reference_pkt_num(ppkt,true);
                        call show_rnum(rnum);
```
if rnum = lost_pkt_num {
    call on_purpose_lost_packet_event(host,src,dst,last_zrtt_pkt);
} else {
```
                            var res := net_prot.decrypt_quic(tls_id,rnum,ppkt);
                            var dcil : stream_pos := bfe[0][7](ppkt.value(5));
                            var ikm := cid_to_bytes(0,1); # dcid
                            if(~dcil = 0) {
                                client_initial_dcil := dcil;
                                ikm := ppkt.segment(6,6+dcil); # dcid
                            };
                            var dcid : cid := bytes_to_cid(ikm);
                            total_data_received := total_data_received + ppkt.size;
```
if total_data_received > 3 * total_data_sent { # Only for server
    call show_data_received(total_data_received);
    call show_data_sent(total_data_sent);
    if ~address_validated {
        anti_amplification_limit_reached := true;
    } else {
        anti_amplification_limit_reached := false;
    }
};
```
                            call on_datagram_received(dst, dcid, ppkt);
                            if res.ok {
                                var is_pad := is_padding_packet(res.payload); # For picoquic  client
                                if is_pad { #is_pad | is_rand_pad
                                    call padding_packet_event(host,src,dst,ppkt);
                                } else {
                                    call clear_packet(src,dst,rnum,res.data);
                                    var pkt := quic_packet_serdes.from_bytes(res.data);
                                    pkt.seq_num := net_prot.correct_pnum(rnum,pkt.seq_num,net_prot.get_pnum_len(res.data));
```
if pkt.seq_num = lost_pkt_num {
    call on_purpose_lost_packet_event(host,src,dst,last_zrtt_pkt);
} else {
```
                                        call recv_packet(host,src,dst,pkt);
                                        call infer_tls_events(src,dst,pkt);   # infer any TLS events on server side
                                        call packet_event(src,dst,pkt);       # also an inferred event
                                        call on_packet_received(src,dst,pkt,last_datagram_received_size);
```
};
```
                                };
                            } else {
                                call undecryptable_packet_event(host,src,dst,ppkt);
                            };
```
};
```
                    };
                    idx := idx.next;
                };
                version_not_found(src) := false;
                call show_last_datagram_size(last_datagram_received_size);
                if ~first_datagram_received & host = endpoint_id.server { # for client tests
                    require last_datagram_received_size + 8 > 1200; # 8 is for UDP datagram header
                    first_datagram_received := true;
                };
                last_datagram_received_size := 0;
            }
            import action show_data_received(s:stream_pos)
            import action show_data_sent(s:stream_pos)
            import action show_rnum(s:pkt_num)
            import action show_recv_debug_ev(src:ip.endpoint,dst:ip.endpoint,scid:cid,dcid:cid,tls_id:tls_api.id)
            import action show_update_(cid:cid,tls_id:tls_api.id,ep:ip.endpoint)
        }
    }


    object server_endpoint = {
        ...

        module server_quic(address:ip.addr,port:ip.port) = {
```
variant this of server_endpoint = struct { }
```
            individual ep        : ip.endpoint
            individual tls_id    : tls_api.id
            individual enc_level : quic_packet_type
            individual lost_pkt_num : pkt_num
```
}

```
            after init {
                enc_level := quic_packet_type.initial;
                ep.protocol := ip.udp;
                ep.addr := address;
                ep.port := port;
                if ep.addr = 0x7f000001 {
                    ep.interface := ip.lo;
                } else {
                    ep.interface := ip.ivy;
                }
                lost_pkt_num := 0xa; # 0xFFFFFF; # means we do not loss packet on purposes
            }

            action set_ep(e:ip.endpoint) = {
                ep := e;
            }

            action set_tls_id(e:tls_api.id) = {
                tls_id := e;
            }

            action behavior(host:endpoint_id, s:quic_net.socket, src:ip.endpoint, pkts:net_prot.arr) = {
                var idx := pkts.begin;
                while idx < pkts.end {
                    var ppkt := pkts.value(idx);
                    var header := ppkt.value(0);
                    var hdr_type : type_bits := bfe[0][6](ppkt.value(0));
                    var tt := bvand(hdr_type,0x30);
                    var is_long : bool := bvand(0x80,header) ~= 0;
                    var version := ppkt.segment(1,1+4);
                    var bversion := bytes_to_version(version);
                    var ptype : byte := bvand(0x30,header);

                    var dst := server.ep; #dst_tls_id(dst); # todo multiple

                    var tls_id := src_tls_id(dst); # todo multiple

                    if zrtt_pkt_set & ~zrtt_pkt_process {
                        zrtt_pkt_process := true;
                        var rnum := reference_pkt_num(last_zrtt_pkt,true);
                        call show_rnum(rnum);
```
if rnum = lost_pkt_num {
    call on_purpose_lost_packet_event(host,src,dst,last_zrtt_pkt); # TODO bug never called
} else {
```
                            var res := net_prot.decrypt_quic(tls_id,rnum,last_zrtt_pkt);
                            var dcil : stream_pos := bfe[0][7](ppkt.value(5));
                            var ikm := cid_to_bytes(0,1); # dcid
                            if(~dcil = 0) {
                                client_initial_dcil := dcil;
                                ikm := ppkt.segment(6,6+dcil); # dcid
                            };
                            var dcid : cid := bytes_to_cid(ikm);
                            total_data_received := total_data_received + ppkt.size;
                            if total_data_received > 3 * total_data_sent {
                                call show_data_received(total_data_received);
                                call show_data_sent(total_data_sent);
                                if ~address_validated {
                                    anti_amplification_limit_reached := true;
                                } else {
                                    anti_amplification_limit_reached := false;
                                }
                            };
                            call on_datagram_received(dst, dcid, ppkt);
```
call set_loss_detection_timer(dst, dcid);
if loss_detection_timer < time_api.c_timer.now_micros {
    call on_loss_detection_timeout();
};
```
                            if res.ok {
                                if ~(bversion = 0) {
```
for client test, 0rtt packet
```
                                    call tls_client_0rtt_response(src,dst,res.data);
                                };
                            } else {
                                call undecryptable_packet_event(host,src,dst,last_zrtt_pkt);
                            };
```
}
```
                    };
                    if bvand(ppkt.value(0),0xf0) = 0xc0 {
```
for client test
```
                        call tls_client_initial_response(src,dst,ppkt)
                    };
                    var rnum := reference_pkt_num(ppkt,true);
```
call show_rnum(rnum);
if rnum = lost_pkt_num {
    call on_purpose_lost_packet_event(host,src,dst,last_zrtt_pkt);
} else {
```
                        var res := net_prot.decrypt_quic(tls_id,rnum,ppkt);
                        var dcil : stream_pos := bfe[0][7](ppkt.value(5));
                        var ikm := cid_to_bytes(0,1); # dcid
                        if(~dcil = 0) {
                            client_initial_dcil := dcil;
                            ikm := ppkt.segment(6,6+dcil); # dcid
                        };
                        var dcid : cid := bytes_to_cid(ikm);
                        total_data_received := total_data_received + ppkt.size;
                        if total_data_received > 3 * total_data_sent {
                            call show_data_received(total_data_received);
                            call show_data_sent(total_data_sent);
                            if ~address_validated {
                                anti_amplification_limit_reached := true;
                            } else {
                                anti_amplification_limit_reached := false;
                            }
                        };
                        call on_datagram_received(dst, dcid, ppkt);
                        if res.ok {
                            var is_pad := is_padding_packet(res.payload); # For picoquic  client
                            if is_pad { #is_pad | is_rand_pad
                                call padding_packet_event(host,src,dst,ppkt);
                            } else if is_long & tt = 0x10  & ~(bversion = 0) {
```
for client test, 0rtt packet
A short header has no type and no version: of these two bits
one is the spin bit and the other is encrypted, and the
destination ID begins where the version would be.
```
                                call tls_client_0rtt_response(src,dst,res.data);
                            } else {
                                call clear_packet(src,dst,rnum,res.data);
                                var pkt := quic_packet_serdes.from_bytes(res.data);
                                pkt.seq_num := net_prot.correct_pnum(rnum,pkt.seq_num,net_prot.get_pnum_len(res.data));
```
if pkt.seq_num = lost_pkt_num {
    call on_purpose_lost_packet_event(host,src,dst,last_zrtt_pkt);
} else {
```
                                    call recv_packet(host,src,dst,pkt);
                                    call infer_tls_events(src,dst,pkt);   # infer any TLS events on server side
                                    call packet_event(src,dst,pkt);       # also an inferred event
                                    call on_packet_received(src,dst,pkt,last_datagram_received_size);
                                    if nclients > 1 {
                                        var cdx := the_cids.begin;
                                        while cdx < the_cids.end {
                                            var tcid := the_cids.value(cdx);
                                            if bvand(ppkt.value(0),0xf0) = 0xc0 & ~connected(tcid) {
```
for client test
```
                                                call app_server_open_event(dst,src,tcid,pkt.src_cid);  # [1]
                                            };
                                            cdx := cdx.next;
                                        }
                                    } else {
                                        if bvand(ppkt.value(0),0xf0) = 0xc0 & ~connected(the_cid) {
```
for client test
```
                                            call app_server_open_event(dst,src,the_cid,pkt.src_cid);  # [1]
                                        };
                                    };
```
};
```
                            };
                        } else {
                            call undecryptable_packet_event(host,src,dst,ppkt);
                        };
```
};
```
                    idx := idx.next;
                };
                version_not_found(src) := false;
                call show_last_datagram_size(last_datagram_received_size);
                if ~first_datagram_received { # for client tests
```
require last_datagram_received_size + 8 > 1200; # 8 is for UDP datagram header TODO
```
                    first_datagram_received := true;
                };
                last_datagram_received_size := 0;
            }
            import action show_data_received(s:stream_pos)
            import action show_data_sent(s:stream_pos)
            import action show_rnum(s:pkt_num)
            import action show_recv_debug_ev(src:ip.endpoint,dst:ip.endpoint,scid:cid,dcid:cid,tls_id:tls_api.id)
            import action show_update_(cid:cid,tls_id:tls_api.id,ep:ip.endpoint)
            import action show_last_datagram_size(s:stream_pos)
        }
    }
}

action double_cid(c:cid) returns(res:cid) = {
    <<<
    res.val = c.val * 2;
    >>>
}

import action show_endpoint(e:endpoint)
```
