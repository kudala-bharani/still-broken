#!/bin/sh
# Open a pinned case from the local cache. Only --fetch permits a public download.
set -eu
CDPATH= cd -P -- "$(dirname -- "$0")"
python="$(/bin/sh './Launch Still Broken.command' --python)"
if [ "$#" -eq 0 ]; then
   set -- --open
fi
exec "$python" -IBS scripts/replay_issue.py "$@"
