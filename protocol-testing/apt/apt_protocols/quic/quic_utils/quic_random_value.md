
```
include quic_types

# These functions draw from the one sequence that the tester starts with its
# seed= option, before it builds the model. None of them may call srand: that
# starts the sequence again, and the option then decides nothing.

action random_stream_pos(min:stream_pos,max:stream_pos) returns (res:stream_pos)

action greater_stream_pos(min:stream_pos) returns (res:stream_pos)

action lower_stream_pos(max:stream_pos) returns (res:stream_pos)

implementation {
    implement random_stream_pos(min:stream_pos,max:stream_pos) {
       <<<
       res = 0;
       res = ::rand()% (max-min+1) + min;
       std::cerr << "between random: " << res << "\n";
       >>>
    }

    implement greater_stream_pos(min:stream_pos) {
       <<<
       res = 0;
       res = ::rand()%32767 + (min+1);
       std::cerr << "greater random: " << res << "\n";
       >>>
    }

    implement lower_stream_pos(max:stream_pos) {
       <<<
       res = 0;
       res = ::rand()%(max-1) + 0;
       std::cerr << "lower random: " << res << "\n";
       >>>
    }
}


action random_stream_id(min:stream_id,max:stream_id) returns (res:stream_id)

action greater_stream_id(min:stream_id) returns (res:stream_id)

action lower_stream_id(max:stream_id) returns (res:stream_id)

implementation {
    implement random_stream_id(min:stream_id,max:stream_id) {
       <<<
       res = 0;
       res = ::rand()% (max-min+1) + min;
       std::cerr << "between random: " << res << "\n";
       >>>
    }

    implement greater_stream_id(min:stream_id) {
       <<<
       res = 0;
       res = ::rand()%32767 + (min+1);
       std::cerr << "greater random: " << res << "\n";
       >>>
    }

    implement lower_stream_id(max:stream_id) {
       <<<
       res = 0;
       res = ::rand()%(max-1) + 0;
       std::cerr << "lower random: " << res << "\n";
       >>>
    }
}



action random_stream_data(min:stream_pos,max:stream_pos,len:stream_pos) returns (res:stream_data)

implementation {
    implement random_stream_data(min:stream_pos,max:stream_pos,len:stream_pos) {
       <<<
       // 128 + 40 (38..) bit = 2^168 value = 21 bytes
       res.resize(len);
       for (unsigned i = 0; i < len; i++) {
         res[len-i-1] =  0xff & ::rand()%(max-min+1) + min;
       }
       std::cerr << "between random: " << res << "\n";
       >>>
    }
}

action random_microsecs(min:milliseconds,max:milliseconds) returns (res:milliseconds)

action greater_microsecs(min:milliseconds) returns (res:milliseconds)

action greater_microseconds(min:microseconds) returns (res:microseconds)

action lower_microsecs(max:milliseconds) returns (res:milliseconds)

implementation {
    implement random_microsecs(min:milliseconds,max:milliseconds) {
       <<<
       res = 0;
       res = ::rand()%(max-min+1) + min*1000;
       std::cerr << "between random: " << res << "\n";
       >>>
    }

    implement greater_microsecs(min:milliseconds) {
       <<<
       res = 0;
       res = ::rand()%32767 + (min+1);
       std::cerr << "greater random: " << res << "\n";
       >>>
    }

    implement greater_microseconds(min:microseconds) {
       <<<
       res = 0;
       res = ::rand()%32767 + (min+1);
       std::cerr << "greater random: " << res << "\n";
       >>>
    }

    implement lower_microsecs(max:milliseconds) {
       <<<
       res = 0;
       res = ::rand()%(max-1) + 0;
       std::cerr << "lower random: " << res << "\n";
       >>>
    }
}
```
