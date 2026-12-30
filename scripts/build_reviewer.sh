#!/bin/sh
# Optional. The web app and release runner need neither Xcode nor a hosted model.
set -eu
cd "$(dirname "$0")/.."
if [ "$(uname -s)" != Darwin ]; then
  echo 'The on-device reviewer needs macOS 26 and Apple Intelligence.' >&2
  exit 1
fi
mkdir -p .work/native .work/tmp
temp=$(mktemp -d "$PWD/.work/tmp/reviewer.XXXXXXXX")
trap 'rm -rf "$temp"' EXIT
xcrun swiftc -O -parse-as-library -module-cache-path "$temp" native/ScopeReview.swift -o "$temp/reviewer"
mv "$temp/reviewer" .work/native/reviewer
.work/native/reviewer --status
