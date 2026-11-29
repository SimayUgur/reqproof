#!/usr/bin/env sh
# Forwards Claude Code hook input (stdin) to `reqproof hook <event>`.
# If reqproof is not installed, exit quietly so the session is never blocked by a missing tool.
event="$1"
case "$event" in
  stop|session-start) ;;
  *) exit 0 ;;
esac
if ! command -v reqproof >/dev/null 2>&1; then
  exit 0
fi
exec reqproof hook "$event"
