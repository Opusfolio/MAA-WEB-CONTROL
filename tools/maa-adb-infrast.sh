#!/bin/sh
# Host-pinned Linux ADB entry point. Only the exact PNG command can change backend.
set -eu
: "${MAA_WEB_FAST_ADB_PATH:?host must provide the original fast ADB path}"
: "${MAA_WEB_ADB_CAPTURE_DIR:?host must provide a private runtime directory}"
if [ "$#" = 5 ] && [ "$1" = -s ] && [ -n "$2" ] && [ "$3" = exec-out ] &&
   [ "$4" = screencap ] && [ "$5" = -p ] && [ -d "$MAA_WEB_ADB_CAPTURE_DIR/infrast-native" ]; then
    exec /usr/bin/adb "$@"
fi
exec "$MAA_WEB_FAST_ADB_PATH" "$@"
