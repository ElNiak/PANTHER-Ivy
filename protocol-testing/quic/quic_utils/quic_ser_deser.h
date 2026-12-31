#ifndef __quic_ser_deser_h__
#define __quic_ser_deser_h__
extern int scid_h;
extern int dcid_h;
//extern bool handshake_finished;
//extern bool handshake_done_send;
#include <iomanip>
#include <inttypes.h>
#include <cstdlib>
#include <map>
#include <vector>


    /*typedef struct transport_error_struct {
        const char *name;
        int value;
    } *transport_error_struct_ptr;

    struct transport_error_map : hash_space::hash_map<std::string,int> {};

    struct transport_error_struct transport_error_codes[17] = {
        {"no_error",0x0},
        {"internal_error",0x1},
        {"server_busy",0x2},
        {"flow_control_error",0x3},
        {"stream_limit_error",0x4},
        {"stream_state_error",0x5},
        {"final_size_error",0x6},
        {"frame_encoding_error",0x7},
        {"transport_parameter_error",0x8},
        {"connection_id_limit_error",0x9},
        {"protocol_violation",0xa},
        {"invalid_token",0xb},
        {"application_error",0xc},
        {"crypto_buffer_exceeded",0xd},
        {"crypto_error",-1},
       {0,0}
    };
    transport_error_map transport_error_codes_map;

    void transport_error_name_map(transport_error_struct *vals, transport_error_map &map) {
        while (vals->name) {
            map[vals->name] = vals->value;
            vals++;
        }
    }*/


typedef __int128_t int128_t;
typedef __uint128_t uint128_t;

//https://stackoverflow.com/questions/25114597/how-to-print-int128-in-g

std::ostream &
operator<<(std::ostream &dest, __int128_t value)
{
    std::ostream::sentry s(dest);
    if (s)
    {
        __uint128_t tmp = value < 0 ? -value : value;
        char buffer[128];
        char *d = std::end(buffer);
        do
        {
            --d;
            *d = "0123456789"[tmp % 10];
            tmp /= 10;
        } while (tmp != 0);
        if (value < 0)
        {
            --d;
            *d = '-';
        }
        int len = std::end(buffer) - d;
        if (dest.rdbuf()->sputn(d, len) != len)
        {
            dest.setstate(std::ios_base::badbit);
        }
    }
    return dest;
}

// Connection identifiers of up to 20 bytes
// ----------------------------------------
//
// The model holds a connection identifier as a number of 16 bytes. A longer one
// loses its leading bytes there, and the standard allows longer ones: "In QUIC
// version 1, this value MUST NOT exceed 20 bytes." [rfc9000:17.2] So the bytes of
// every identifier of 16 to 20 bytes that arrives are kept in quic_long_cids, under
// its number. Whoever writes an identifier gives its number and its length, and gets
// these bytes back. All other identifiers are written from the number alone.
//
// A number does not tell how long its identifier is, and the other side can give its
// identifiers different lengths. So quic_cid_lens has the length of every identifier of 1
// to 20 bytes that was read from a packet, a frame or a preferred address. The writers of
// normal, 0-RTT and Retry packets write the destination with quic_write_dcid, which takes
// the length from there. The source is the tester's own identifier: quic_cid_len has its
// length.
//
// A destination that was not read there is one of two kinds. A client made it up for its
// first packet: it has 8 bytes, since without a Retry the shims make the keys of that
// packet from 8 bytes, and "This Destination Connection ID MUST be at least 8 bytes in
// length." [rfc9000:7.2] Or a shim took it from the bytes of a packet that the tester did
// not decrypt: the client's own one, which the tester's Retry goes to. quic_ser_retry.ivy
// notes its length, the one of the last long packet, unless its bytes are kept (from 16
// bytes on): then those give the length.
//
// An identifier of the other side and one of the tester can be the same number in two
// lengths. In 8 bytes the number 1 is the tester's own; in 16 it can be the other side's.
// So the writers name the tester's own ones (quic_write_own_cid) before the other side can
// use them, and their lengths are in quic_own_cid_lens. When the other side itself gives
// one number in two lengths, the model cannot tell the two apart. The length that arrived
// last counts, unless it is that of the tester's own identifier with this number. Only two
// of 16 to 20 bytes end the test.
//
// The writers of version negotiation, forged and relayed packets have lengths of their
// own.
//
// Every place that reads or writes an identifier calls quic_read_cid,
// quic_cid_from_bytes, quic_write_cid or quic_cid_to_bytes, or a function here that
// calls one of them. The Retry tag in
// tls_picotls.ivy does so where QUIC_KEEPS_LONG_CIDS is defined. Only
// stream_id_to_cid, cid_to_stream_id and cid_to_stream_pos in quic_frame.ivy do
// not, and nothing calls them.
//
// quic_cid_number keeps nothing. It is for bytes that the other side did not send
// as an identifier: the tester's own packets, which it reads again to protect them,
// and the bytes of a short packet at the place where a long one has an identifier.
// The tester's own TLS messages do not go through it. The parser that reads the other
// side's messages reads them too, so their identifiers are kept and compared as well.
#define QUIC_KEEPS_LONG_CIDS
const int QUIC_CID_NUMBER_LEN = 16;
const int QUIC_CID_MAX_LEN = 20;
std::map<int128_t, std::vector<unsigned char> > quic_long_cids;
std::map<int128_t, int> quic_cid_lens;
std::map<int128_t, int> quic_own_cid_lens;
// The destination identifier of the last short packet that the tester wrote.
std::vector<unsigned char> quic_short_dcid;

// Forget all identifiers, at the start of a run.
void quic_forget_cids()
{
    quic_long_cids.clear();
    quic_cid_lens.clear();
    quic_own_cid_lens.clear();
    quic_short_dcid.clear();
}

// Keep the bytes of an identifier that its number does not hold. Two identifiers
// with the same last 16 bytes are one number, so the model cannot tell them apart
// and the test cannot judge the other side: it ends as inconclusive.
void quic_keep_cid(int128_t number, const std::vector<unsigned char> &bytes)
{
    if (bytes.size() < QUIC_CID_NUMBER_LEN || bytes.size() > QUIC_CID_MAX_LEN)
        return;
    std::vector<unsigned char> &kept = quic_long_cids[number];
    if (kept.empty())
        kept = bytes;
    if (kept != bytes)
    {
        __ivy_out << "test_inconclusive(two connection identifiers end in the same "
                  << "16 bytes, and the tester cannot tell them apart)" << std::endl;
        exit(0);
    }
}

// Note the length of an identifier that arrived, unless it is the tester's own one. An
// empty one is none: a short packet is read as if it had an empty source identifier.
void quic_note_cid_len(int128_t number, int len)
{
    if (len < 1 || len > QUIC_CID_MAX_LEN)
        return;
    std::map<int128_t, int>::const_iterator own = quic_own_cid_lens.find(number);
    if (own == quic_own_cid_lens.end() || own->second != len)
        quic_cid_lens[number] = len;
}

// The number of a sequence of bytes.
template <class byte_sequence>
int128_t quic_cid_number(const byte_sequence &bytes)
{
    uint128_t number = 0;
    for (unsigned i = 0; i < bytes.size(); i++)
        number = (number << 8) | (unsigned char)bytes[i];
    return number;
}

// The number of an identifier that arrived, given as a sequence of bytes.
template <class byte_sequence>
int128_t quic_cid_from_bytes(const byte_sequence &bytes)
{
    int128_t number = quic_cid_number(bytes);
    quic_keep_cid(number, std::vector<unsigned char>(bytes.begin(), bytes.end()));
    return number;
}

// Read an identifier of len bytes from a transport parameter. Only the one of a preferred
// address is not in a packet too, so only that one's length is noted, and only if none is
// noted for its number: the messages of both sides are read here.
void quic_read_tls_cid(ivy_binary_deser_128 &from, int128_t &number, int len,
                       bool preferred)
{
    int start = from.pos;
    from.getn(number, len);
    quic_keep_cid(number, std::vector<unsigned char>(from.inp.begin() + start,
                                                     from.inp.begin() + from.pos));
    if (preferred && !quic_cid_lens.count(number))
        quic_note_cid_len(number, len);
}

// Read an identifier of len bytes from a packet.
void quic_read_cid(ivy_binary_deser_128 &from, int128_t &number, int len)
{
    quic_read_tls_cid(from, number, len, false);
    quic_note_cid_len(number, len);
}

// The len bytes of an identifier. The number has no byte before its first 16, so
// they are 0 in an identifier that is not kept.
std::vector<unsigned char> quic_cid_to_bytes(int128_t number, int len)
{
    std::map<int128_t, std::vector<unsigned char> >::const_iterator kept =
        quic_long_cids.find(number);
    if (kept != quic_long_cids.end() && (int)kept->second.size() == len)
        return kept->second;
    std::vector<unsigned char> bytes;
    for (int i = len - 1; i >= 0; i--)
        bytes.push_back(i < QUIC_CID_NUMBER_LEN ? (number >> (8 * i)) & 0xff : 0);
    return bytes;
}

// The length of an identifier that no reader noted: the one that the tester gave it, else
// that of its kept bytes, else the one that is given. The kept bytes can be those of the
// other side's identifier with the same number, so the tester's own ones come first.
int quic_cid_len(int128_t number, int otherwise)
{
    std::map<int128_t, int>::const_iterator own = quic_own_cid_lens.find(number);
    if (own != quic_own_cid_lens.end())
        return own->second;
    std::map<int128_t, std::vector<unsigned char> >::const_iterator kept =
        quic_long_cids.find(number);
    return kept != quic_long_cids.end() ? (int)kept->second.size() : otherwise;
}

// The length of the identifier in a short packet, which does not name it. The tester
// protects a packet right after it wrote it, so the identifier is the last one that
// quic_write_dcid wrote. In a packet that begins with other bytes, one that an endpoint
// of the attack models received, it is the longest kept identifier that follows the
// first byte, else it has the length that is given.
template <class byte_sequence>
int quic_sent_cid_len(const byte_sequence &packet, int otherwise)
{
    unsigned sent = 0;
    while (sent < quic_short_dcid.size() && sent + 1 < packet.size()
           && (unsigned char)packet[sent + 1] == quic_short_dcid[sent])
        sent++;
    if (sent > 0 && sent == quic_short_dcid.size())
        return sent;
    int len = 0;
    std::map<int128_t, std::vector<unsigned char> >::const_iterator kept;
    for (kept = quic_long_cids.begin(); kept != quic_long_cids.end(); ++kept)
    {
        const std::vector<unsigned char> &bytes = kept->second;
        unsigned same = 0;
        while (same < bytes.size() && same + 1 < packet.size()
               && (unsigned char)packet[same + 1] == bytes[same])
            same++;
        if (same == bytes.size() && (int)same > len)
            len = same;
    }
    return len ? len : otherwise;
}

// Write an identifier as len bytes.
void quic_write_cid(ivy_binary_ser_128 &to, int128_t number, int len)
{
    std::vector<unsigned char> bytes = quic_cid_to_bytes(number, len);
    to.res.insert(to.res.end(), bytes.begin(), bytes.end());
}

// Write an identifier of the tester: a packet's source, or one in a frame. The first length
// that it writes for a number counts. A frame can name the number of the source in use in
// another length, and that must not change the source: "Once a client has received a valid
// Initial packet from the server, it MUST discard any subsequent packet it receives on that
// connection with a different Source Connection ID." [rfc9000:7.2]
// A test can put a length into a frame that no identifier has; that one is not noted.
void quic_write_own_cid(ivy_binary_ser_128 &to, int128_t number, int len)
{
    if (len >= 1 && len <= QUIC_CID_MAX_LEN)
        quic_own_cid_lens.insert(std::make_pair(number, len));
    quic_write_cid(to, number, len);
}

// Write the destination identifier of a packet, after its length where the packet names
// it: a short packet does not. last is the length of the source identifier in the last
// long packet that arrived. If that one was empty, the number 0 is the empty identifier.
void quic_write_dcid(ivy_binary_ser_128 &to, int128_t number, int last, bool long_packet)
{
    int len = quic_cid_len(number, 8);
    if (number == 0 && last == 0)
        len = 0;
    else if (quic_cid_lens.count(number))
        len = quic_cid_lens[number];
    if (long_packet)
        to.setn(len, 1);
    quic_write_cid(to, number, len);
    if (!long_packet)
        quic_short_dcid = quic_cid_to_bytes(number, len);
}

// The transport parameters' fields that hold an identifier.
bool quic_field_is_cid(const std::string &name)
{
    return name == "dcid" || name == "scid" || name == "rcid" || name == "pcid";
}

// How many streams a peer allows, as the model holds it. A peer may allow up to 2^60
// [rfc9000:4.6]. The model's stream_id has 32 bits here and would take the last ones,
// 0 of 2^60, so a number that does not fit counts as the largest one that does.
int128_t quic_stream_limit(int128_t number)
{
    return number > 0xffffffff ? 0xffffffff : number;
}

// The transport parameters' field that holds such a limit, for both kinds of streams.
bool quic_field_is_stream_limit(const std::string &name)
{
    return name == "stream_id_16";
}

typedef struct tls_name_struct
{
    const char *name;
    int128_t value;
    //long long value;
} * tls_name_struct_ptr;
struct tls_name_map : hash_space::hash_map<std::string, int128_t> { };
//struct tls_name_map : hash_space::hash_map<std::string,long long> {};

std::string quic_params[18] = {
    "quic_transport_parameters",
    "initial_max_stream_data_bidi_local",
    "initial_max_data",
    "initial_max_stream_id_bidi",
    "max_idle_timeout",
    "preferred_address",
    "max_packet_size",
    "stateless_reset_token",
    "ack_delay_exponent",
    "initial_max_stream_id_uni",
    "disable_migration",
    "active_connection_id_limit",
    "initial_max_stream_data_bidi_remote",
    "initial_max_stream_data_uni",
    "max_ack_delay",
    "version_information",
    "initial_source_connection_id",
    "loss_bits"
};

struct tls_name_struct tls_field_length_bytes[46] = {
    {"fragment", 2},
    {"content", 2},
    {"content_psk",2},
    {"tls.client_hello", 3},
    {"tls.server_hello", 3},
    {"tls.new_session_ticket", 3},
    {"tls.encrypted_extensions", 3},
    {"tls.finished", 3},
    {"tls.early_data", 2},
    {"tls.pre_shared_key_client", 2},
    {"tls.pre_shared_key_server", 2},
    //{"tls.psk_key_exchange_modes", 2},
    //{"tls.pre_shared_key", 2},
    {"unknown_message_bytes", 3},
    {"session_id", 1},
    {"cipher_suites", 2},
    {"compression_methods", 1},
    {"extensions", 2},
    {"psk_binder", 2},
    {"identity", 2},
   // {"obfuscated_ticket_age", 0},
    {"psk_identities", 2},
    {"quic_transport_parameters", 2},
    //{"transport_parameters",2}, // Parameter length field removal
    {"initial_max_stream_data_bidi_local", 1},
    {"original_destination_connection_id", 1},
    {"initial_max_data", 1},
    {"initial_max_stream_id_bidi", 1},
    {"max_idle_timeout", 1},
    {"preferred_address", 1},
    {"max_packet_size", 1},
    {"stateless_reset_token", 1},
    {"ack_delay_exponent", 1},
    {"initial_max_stream_id_uni", 1},
    {"disable_active_migration", 1},
    {"active_connection_id_limit", 1},
    {"initial_max_stream_data_bidi_remote", 1},
    {"initial_max_stream_data_uni", 1},
    {"max_ack_delay", 1},
    {"initial_source_connection_id", 1},
    {"retry_source_connection_id", 1},
    {"loss_bits", 1},       //for picoquic TODO test
    {"grease_quic_bit", 1}, //for picoquic
    //{"enable_time_stamp",1}, //for picoquic TODO test
    {"min_ack_delay", 1},
    {"version_information", 1},
    {"unknown_transport_parameter", 1},
    {"unknown_ignore", 1},
    //{"max_early_data_size", 2},
    {"ticket_nonce", 1},
    {"ticket", 2},
    {0, 0}};
tls_name_map tls_field_length_bytes_map;

struct tls_name_struct tls_field_bytes[43] = {
    {"version", 2},
    {"client_version", 2}, //0x0303 = 2 bytes
    {"server_version", 2},
    {"etype", 2},
    {"mtype", 1},
    {"gmt_unix_time", 4},
    {"cipher_suites", 2},
    {"the_cipher_suite", 2},
    {"compression_methods", 1},
    {"the_compression_method", 1},
    {"session_id", 1},
    {"content", 1},
    //{"content_psk",1}, //1 108 145
    {"initial_version", 4},
    {"stream_pos_32", -1},
    {"unknown", 0},
    {"stream_id_16", -1},
    {"seconds_16", -1},
    {"stream_pos_16", -1},
    {"exponent_8", -1},
    {"data_8", 16},
    {"dcid", 8},
    {"scid", 8},
    {"rcid", 8},
    {"pcid", 4},
    {"chosen_version", 4},
    {"other_version", 4}, //TODO
    {"ip_addr", 4},
    {"ip_port", 2},
    {"ip6_addr", 16},
    //{"ip6_addr2", 8},
    {"ip6_port", 2},
    {"pref_token", 16},
    {"pcid_len", 1},
    {"max_early_data_size", 4},
    {"ticket_lifetime", 4},
    {"ticket_age_add", 4},
    {"ticket_nonce", 1},
    {"ticket", 1},
    {"psk_binder", 1},
    {"identity", 1},
    {"psk_identities", -1},
    {"obfuscated_ticket_age", 4},
    {"selected_identity", 2},
    {0, 0}};
tls_name_map tls_field_bytes_map;

//TODO check old version
struct tls_name_struct tls_tags[39] = {
    {"tls.handshake_record", 22},
    {"tls.application_data_record", 23},
    {"tls.change_cipher_spec", 20},
    {"tls.client_hello", 1},
    {"tls.server_hello", 2},
    {"tls.encrypted_extensions", 0x08},
    {"tls.finished", 20},
    {"tls.early_data", 0x002a},
    {"tls.psk_key_exchange_modes", 0x002d},
    {"tls.pre_shared_key_client", 0x0029},
    {"tls.pre_shared_key_server", 0x0029},
    {"tls.new_session_ticket", 4},
    {"tls.unknown_message", -1},
    {"tls.unknown_extension", -1},
    {"quic_transport_parameters", 0x39}, //DRAFTversion: 0xffa5 -> TODO test 0x39 - TODO RETRY VULN
    {"initial_max_stream_data_bidi_local", 0x05},
    {"initial_max_data", 0x04},
    {"initial_max_stream_id_bidi", 0x08},
    {"original_destination_connection_id", 0x00},
    {"max_idle_timeout", 0x01},
    {"preferred_address", 0x0d},
    {"max_packet_size", 0x03},
    {"stateless_reset_token", 0x02},
    {"ack_delay_exponent", 0x0a},
    {"initial_max_stream_id_uni", 0x09},
    {"disable_active_migration", 0x0c},
    {"active_connection_id_limit", 0x0e},
    {"initial_max_stream_data_bidi_remote", 0x06},
    {"initial_max_stream_data_uni", 0x07},
    {"max_ack_delay", 0x0b},
    {"initial_source_connection_id", 0x0f},
    {"retry_source_connection_id", 0x10}, //0x10 = 0100 0000 = 2 bytes with varint 0x10
    {"loss_bits", 0x1057},                  //for picoquic
    {"grease_quic_bit", 0x2ab2},            //for picoquic
    //{"enable_time_stamp",0x7158}, //for picoquic
    {"min_ack_delay", -4611686014149009894},       //0xFF02DE1A ||  0xc0000000FF02DE1A (13835058059560541722) OR 8000DE1A
    {"version_information", -4611686018410646565}, //0xFF73DB ||    0xc000000000FF73DB (-4611686018410646565) OR 8000DE1A
    {"unknown_transport_parameter", -2},
    {"unknown_ignore", 0x4042},
    {0, 0}};
tls_name_map tls_tags_map;

struct tls_name_struct tls_tag_bytes[31] = {
    {"tls.unknown_extension", 2},
    {"tls.early_data", 2},
    {"tls.new_session_ticket", 1},
    {"tls.psk_key_exchange_modes", 2},
    {"tls.pre_shared_key_client", 2},
    {"tls.pre_shared_key_server", 2},
    {"quic_transport_parameters", 2},
    {"initial_max_stream_data_bidi_local", 1},
    {"initial_max_data", 1},
    {"initial_max_stream_id_bidi", 1},
    {"max_idle_timeout", 1},
    {"preferred_address", 1},
    {"max_packet_size", 1},
    {"stateless_reset_token", 1},
    {"ack_delay_exponent", 1},
    {"initial_max_stream_id_uni", 1},
    {"original_destination_connection_id", 1},
    {"disable_migration", 1},
    {"active_connection_id_limit", 1},
    {"initial_max_stream_data_bidi_remote", 1},
    {"initial_max_stream_data_uni", 1},
    {"max_ack_delay", 1},
    {"initial_source_connection_id", 1},
    {"retry_source_connection_id", 1},
    {"disable_active_migration", 1},
    {"loss_bits", 2},       //for picoquic
    {"grease_quic_bit", 2}, //for picoquic
    {"min_ack_delay", 8},
    {"version_information", 8},
    {"unknown_ignore", 2},
    //{"enable_time_stamp",2}, //for picoquic
    //{"unknown_transport_parameter",2},
    {0, 0}};
tls_name_map tls_tag_bytes_map;

void tls_make_name_map(tls_name_struct *vals, tls_name_map &map)
{
    while (vals->name)
    {
        map[vals->name] = vals->value;
        vals++;
    }
}

#endif
