
# BGP session-join test

A pure session test. The tester opens the TCP connection, sends its OPEN, then
one KEEPALIVE, then KEEPALIVEs paced by the IUT's own traffic. It generates no
UPDATE and no NOTIFICATION. Received messages of every type are still checked by
the stack's receive-side monitors, and a received NOTIFICATION by the
acceptable_error oracle at `bgp_stack/bgp_notification_message.ivy:146`.

Why no UPDATE, NOTIFICATION or path_attr export: run 2026-10-21_15-21-25 exported
`path_attr.next_hop.handle`, the generator picked next_hop = 0, and the after-mixin
at `bgp_stack/bgp_path_attribute.ivy:414-419` armed is_errored with a queued 3/8.
That satisfied the NOTIFICATION generate guard
(`bgp_stack/bgp_notification_message.ivy:131-135`), so the tester sent three
NOTIFICATIONs for an error it had manufactured itself. [rfc4271:4.5] "A
NOTIFICATION message is sent when an error condition is detected." The tester
detected none.

```
include order
include file
include bgp_shim
include ivy_bgp_speaker_behavior

relation keepalive_sent_on(S:bgp_id, D:bgp_id)

after init {
    getsock(bgp_impl_instance.ep.addr) :=  net.connect(endpoint_id.ivy_speaker, endpoint_id.impl_speaker, bgp_impl_instance.ep.addr);
    pend(bgp_impl_instance.ep.addr) := true;
    keepalive_sent_on(S, D) := false;
    acceptable_error(bgp_error_code.cease_error) := true; # [rfc4271:6.8]
}
```

`keepalive_sent_on(S, D)`: S has sent D a KEEPALIVE that the peer has not yet
answered with traffic of its own. It is keyed to the formals, so the KEEPALIVE
guard reaches the Z3 query (see `bgp_stack/bgp_open_message.ivy:153-160`).

The Cease whitelist: [rfc4271:6.8] "Closing the BGP connection (that results
from the collision resolution procedure) is accomplished by sending the
NOTIFICATION message with the Error Code Cease." Join opens the TCP connection
while the IUT may open its own; run 2026-10-21_14-28-17 got FRR's Cease/7 on the
tester's colliding connection, and the receive-side
`require acceptable_error(...)` at `bgp_stack/bgp_notification_message.ivy:146`
aborted the run before `_finalize`. The entry follows
`bgp_speaker_test_collision.ivy:57-81`. It is per error code, not per subcode,
because the model has no Cease subcode variant
(`bgp_utils/bgp_deser_notification.ivy:85-87`). Accepted cost: it tolerates any
received Cease, and the `existing`-only NOTIFICATION teardown in `bgp_fsm.ivy`
can still idle the surviving session in the model.

One generated OPEN per live connection. [rfc4271:4.2] "After a TCP connection is
established, the first message sent by each side is an OPEN message."

```
before bgp_open_message_event(src:bgp_id,dst:bgp_id,bgp_message:bgp_open_message){
    if _generating {
        require ~open_conn_recv(src, dst, conn_inst.existing); # [rfc4271:4.2]
    }
}
```

KEEPALIVE generation: OPEN first, then one KEEPALIVE, then one more per answer.
`open_conn_recv` is keyed sender-first, so `open_conn_recv(src, dst, existing)`
is set by our own generated OPEN (`bgp_stack/bgp_open_message.ivy:198`) and
cleared by every teardown (`bgp_stack/bgp_fsm.ivy:400-401, :428-429`). The first
KEEPALIVE moves the IUT out of OpenConfirm: [rfc4271:8.2.2] "If the local system
receives a KEEPALIVE message (KeepAliveMsg (Event 26)), the local system: -
restarts the HoldTimer and - changes its state to Established." The latch then
holds until the IUT sends a KEEPALIVE or an UPDATE, so each IUT message releases
at most one tester KEEPALIVE. The IUT sends a KEEPALIVE at least once per its
keepalive interval, and an UPDATE restarts that interval in its place
([rfc4271:8.2.2] "Each time the local system sends a KEEPALIVE or UPDATE message,
it restarts its KeepaliveTimer, unless the negotiated HoldTime value is zero."),
so the tester answers within every interval and the IUT's hold timer is fed
without a timer export. [rfc4271:4.4] "KEEPALIVE messages are exchanged between
peers often enough not to cause the Hold Timer to expire." Our own OPEN re-arms
the latch, so a reconnect does not inherit an unanswered KEEPALIVE.

```
before bgp_keepalive_message_event(src:bgp_id,dst:bgp_id,bgp_message:bgp_keepalive_message){
    if _generating {
        require open_conn_recv(src, dst, conn_inst.existing) & ~keepalive_sent_on(src, dst); # [rfc4271:4.2]
    }
}

after bgp_keepalive_message_event {
    if _generating {
        keepalive_sent_on(src, dst) := true;
    } else {
        keepalive_sent_on(dst, src) := false;
    }
}

after bgp_update_message_event {
    if ~_generating {
        keepalive_sent_on(dst, src) := false;
    }
}

after bgp_open_message_event {
    if _generating {
        keepalive_sent_on(src, dst) := false;
    }
}
```

No NOTIFICATION generation: this test drives no error path, so any is_errored the
model holds was not detected on the wire ([rfc4271:4.5], quoted above). Received
NOTIFICATIONs are still checked at receive against the whitelist.

```
before bgp_notification_message_event(src:bgp_id,dst:bgp_id,bgp_message:bgp_notification_message){
    if _generating {
        require false;
    }
}

export bgp_open_message_event
export bgp_keepalive_message_event

export action _finalize = {
    require conn_state(bgp_impl_instance.bgpid, bgp_ivy_instance_b.bgpid, conn_inst.existing) = bgp_connection_state.established
          | conn_state(bgp_impl_instance.bgpid, bgp_ivy_instance_b.bgpid, conn_inst.existing) = bgp_connection_state.idle;
    # C-leg dormant outside §6.8; collision test exercises C [rfc4271:6.8]
    require open_message_recv(bgp_impl_instance.bgpid); # [rfc4271:4.2]
}
```
