#!/bin/sh
# Only the optional decision study uses this helper. No hosted model or API key.
set -eu
cd "$(dirname "$0")/.."
if [ "$(uname -s)" != Darwin ]; then
  echo "Recording requires macOS 26 or newer and Apple Intelligence." >&2
  exit 1
fi
mkdir -p .work/native .work/tmp
temp=$(mktemp -d "$PWD/.work/tmp/study.XXXXXXXX")
trap 'rm -rf "$temp"' EXIT
xcrun swiftc -O -parse-as-library -module-cache-path "$temp/cache" native/DecisionStudy.swift -o "$temp/study"
mv "$temp/study" .work/native/study
.work/native/study --status
