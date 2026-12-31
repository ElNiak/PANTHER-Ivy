#!/bin/bash
# Run the two connections of the early-data test, one after the other, against
# the same running server.
#
# Usage:
#   bash run_early_data_pair.sh <first tester> [argument]... -- <second tester> [argument]...
#
# The first tester makes an ordinary connection. ZERORTT_TEST is set for it
# alone, so its TLS layer saves the session ticket that the server sends; a test
# of a server saves its seven limits. The second tester reads both and sends
# early data. The eight files are named by the environment, below.
#
# The two testers' output goes to this script's own stdout and stderr, so one
# verdict is read from both. Four things keep that verdict right:
# - The line test_completed says that a run came to its end. The first tester's
#   is renamed, or a second tester that ends without a word would pass.
# - The second tester runs only when the first exits with 0. Otherwise the
#   first one's failure or crash is the result, and its status is the script's.
#   A first one that exits with 0 but never printed the line did not end its
#   test: the run is inconclusive, and the second does not start. The reason
#   is the first tester's own test_inconclusive line, or this script's when
#   the tester gave none. Nor does the second start when the server closed the
#   first connection too early for its test; the first tester's line says so.
# - An empty line comes before the second tester's output and before a message
#   of this script, so that a line left unfinished cannot swallow the next one.
# - Each tester runs as a command of its own in a shell that outlives it, so
#   the shell reports a crash on stderr ("Segmentation fault").
#
# Call this script under one time limit (timeout N bash run_early_data_pair.sh
# ...): the limit then ends both testers, whichever runs, and the script says
# which connection that was, unless the second has already printed its result.

usage() {
  echo "usage: run_early_data_pair.sh <first tester> [argument]... -- <second tester> [argument]..." >&2
  exit 2
}

# A run that cannot test the server says why, on a line of its own.
stop_inconclusive() {
  printf '\n%s\n' "test_inconclusive($1)"
  exit 0
}

first=()
while [ $# -gt 0 ] && [ "$1" != "--" ]; do
  first+=("$1")
  shift
done
[ ${#first[@]} -gt 0 ] && [ $# -gt 1 ] || usage
shift
second=("$@")

# A tester that did not compile is missing. Nothing is printed on stdout then:
# the result is the compile's own status, when it failed.
for tester in "${first[0]}" "${second[0]}"; do
  if [ ! -x "$tester" ]; then
    echo "no tester $tester: neither connection is made" >&2
    exit 127
  fi
done

# Empty the eight files, so that nothing of an earlier run is taken for this
# one's, and so that a folder that cannot be written is found before a
# connection is made.
for name in \
  SESSION_TICKET_FILE \
  initial_max_stream_id_bidi \
  initial_max_stream_id_uni \
  active_connection_id_limit \
  initial_max_stream_data_bidi_local \
  initial_max_stream_data_bidi_remote \
  initial_max_stream_data_uni \
  initial_max_data; do
  file=${!name:-}
  [ -n "$file" ] || stop_inconclusive "the environment names no file in $name"
  mkdir -p "$(dirname "$file")" 2>/dev/null
  { : >"$file"; } 2>/dev/null || stop_inconclusive "cannot write $file, the file in $name"
done

# When the time limit ends the run, timeout signals every program of it. Bash
# waits for the tester before it runs this trap, so all that the tester printed
# comes before the message, and no other tester starts. The empty line ends one
# that the tester may have left unfinished. A failure printed before the limit
# is still the verdict. A second tester that has already printed its result
# keeps it: the script then adds nothing.
half=first
seen=$SESSION_TICKET_FILE.result_seen
time_limit_reached() {
  local result=$(cat "$seen" 2>/dev/null)
  rm -f "$seen"
  [ "$half" = first ] || [ -z "$result" ] || exit 0
  printf '\n%s\n' "test_inconclusive(the time limit covers two connections and ended the run during the $half one)"
  exit 143
}
trap time_limit_reached TERM

# A filter ignores the time limit's signal: it ends when its tester closes its
# output, after passing on all of it. -u passes on each line at once, and w also
# writes the lines that give a tester's result to a file. For the first tester
# that is its renamed line, or why the run is inconclusive. For the second it is
# each line that decides the verdict: the end of the test, a failure, or why the
# run is inconclusive.
(
  ZERORTT_TEST=1 "${first[@]}"
  exit $?
) | (
  trap '' TERM
  LC_ALL=C exec sed -u -e "/^test_inconclusive(.*)\$/w $seen" \
    -e "s/^test_completed\$/first_connection_completed/w $seen"
)
status=${PIPESTATUS[0]}
ended=$(cat "$seen")
rm -f "$seen"
if [ "$status" -ne 0 ]; then
  echo "The first connection's tester exited $status: the second connection is not made" >&2
  exit "$status"
fi
case $ended in
  *"test_inconclusive(the server closed the first connection,"*)
    echo "The server closed the first connection: the second one is not made" >&2
    exit 0
    ;;
  *first_connection_completed*) ;;
  "") stop_inconclusive "the first connection did not end its test" ;;
  *) exit 0 ;;
esac

half=second
echo
(
  "${second[@]}"
  exit $?
) | (
  trap '' TERM
  result='^test_completed$|^test_inconclusive\(.*\)$|(assertion|assumption)_failed\('
  LC_ALL=C exec sed -u -E "/$result/w $seen"
)
status=${PIPESTATUS[0]}
# The second tester has ended by itself: the limit no longer changes its result.
trap '' TERM
rm -f "$seen"
exit "$status"
