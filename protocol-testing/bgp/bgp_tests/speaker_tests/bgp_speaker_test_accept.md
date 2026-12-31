
```
include order
include file
include bgp_shim
include ivy_bgp_speaker_behavior
include bgp_scenario_builder

relation slept_bgp
relation keepalive_sent

after init {
    getsock(bgp_impl_instance.ep.addr) :=  net.connect_accept(endpoint_id.ivy_speaker, endpoint_id.impl_speaker, bgp_impl_instance.ep.addr);
    pend(bgp_impl_instance.ep.addr) := true;
    slept_bgp := false;
    keepalive_sent := false;
}



before bgp_open_message_event(src:bgp_id,dst:bgp_id,bgp_message:bgp_open_message){
    if _generating {
        require ~open_conn_recv(src, dst, conn_inst.existing); # [rfc4271:4.2]
    }
}

before bgp_update_message_event(src:bgp_id,dst:bgp_id,bgp_message:bgp_update_message){
    if _generating {

    }
}

before bgp_keepalive_message_event(src:bgp_id,dst:bgp_id,bgp_message:bgp_keepalive_message){
    if _generating {

    }
}

before bgp_notification_message_event(src:bgp_id,dst:bgp_id,bgp_message:bgp_notification_message){
    if _generating {

    }
}

```

UPDATEs come only from the deterministic builder. Exporting
`bgp_update_message_event` and the three `path_attr` handles directly let the
solver pick an UPDATE with NLRI while `as_path_present(src)` was unconstrained
state, and run 2026-10-21_14-32-42 failed `require as_path_present(src)` at
`bgp_stack/bgp_update_message.ivy:120` (verifier catalog #255).
`generate_update_announce_single` queues ORIGIN, AS_PATH and NEXT_HOP itself
before the event fires. It is gated on Ivy's own KEEPALIVE [rfc4271:8.2.2], as in
`bgp_speaker_test_update_announce.ivy`.

```
before generate_update_announce_single(src:bgp_id, dst:bgp_id) {
    if _generating {
        require keepalive_sent;
    }
}

after bgp_keepalive_message_event {
    if _generating {
        keepalive_sent := true;
    }
}

export bgp_open_message_event
export bgp_keepalive_message_event
export bgp_notification_message_event
export generate_update_announce_single
```

`_finalize` witnesses session acceptance only. There is no `require update_sent`
and no [rfc4271:4.3] tag: the UPDATE is optional traffic, and the announce
obligation belongs to `bgp_speaker_test_update_announce.ivy`.

```
export action _finalize = {
    require conn_state(bgp_impl_instance.bgpid, bgp_ivy_instance_b.bgpid, conn_inst.existing) = bgp_connection_state.established
          | conn_state(bgp_impl_instance.bgpid, bgp_ivy_instance_b.bgpid, conn_inst.existing) = bgp_connection_state.idle;
    require open_message_recv(bgp_impl_instance.bgpid); # [rfc4271:4.2]
}
```
