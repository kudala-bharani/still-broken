#!/bin/sh
set -eu
cd -P "$(dirname "$0")"
python="$(sh './Launch Still Broken.command' --python)"
exec "$python" -EsBS -m workbench.study serve --port 0 --open "$@"
