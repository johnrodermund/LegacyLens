#!/bin/sh
# Entry point the runner uses. The source arrives base64-encoded in LENS_SOURCE_B64 (and, for
# merge, the extra file in LENS_ADD_B64),
# because the runner cannot bind-mount its own files into a container the host starts.
# Results leave as a tar of /out on stdout, because Docker cannot copy out of a tmpfs.
set -u
mkdir -p /work/in /out
if [ -n "${LENS_SOURCE_B64:-}" ]; then
  rel="$(echo "$TEST_CLASS" | tr . /).java"
  mkdir -p "/work/in/$(dirname "$rel")"
  printf '%s' "$LENS_SOURCE_B64" | base64 -d > "/work/in/$rel"
  unset LENS_SOURCE_B64
fi
# merge only: the file whose test methods are added, outside IN_DIR so it is never compiled.
if [ -n "${LENS_ADD_B64:-}" ]; then
  mkdir -p /work/add
  printf '%s' "$LENS_ADD_B64" | base64 -d > /work/add/Extra.java
  unset LENS_ADD_B64
fi
# `timeout` runs the job in its own process group and kills the whole group, so a hung
# test JVM dies with it. Whatever finished before the limit is still returned.
IN_DIR=/work/in timeout -s KILL "${LENS_TIMEOUT_S:-120}" sh /run.sh > /out/run.log 2>&1
rc=$?
[ "$rc" -eq 137 ] && touch /out/timed_out
echo "$rc" > /out/exit_code
echo "@@LENS-OUT@@"
tar -C /out -cf - . | base64 -w0
echo
echo "@@LENS-END@@"
