#!/bin/sh
# Copies the build into the volume unless the volume already holds this commit,
# then idles so `compose up --abort-on-container-exit` does not stop the stack.
set -eu
rm -f /tmp/done
if [ "$(cat /ofbiz/COMMIT 2>/dev/null || true)" != "$(cat /export/COMMIT)" ]; then
    find /ofbiz -mindepth 1 -delete
    cp -r /export/. /ofbiz/
fi
touch /tmp/done
exec sleep infinity
