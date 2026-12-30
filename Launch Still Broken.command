#!/bin/sh
# Start the already-built workbench. This launcher never downloads dependencies.
set -eu

usage() {
  cat >&2 <<'END'
Usage
  sh './Launch Still Broken.command' [--no-open] [--literal-only] [--backend NAME]
      [--project PATH [--against PATH | --base-ref REF]]
      [--version-files] [--distribution-metadata NAME] [--dependency-wheel PATH]... [--wheel-modules-only]
      [--literal-table PACKAGE/FILE.py]... [--render-tables]
  sh './Launch Still Broken.command' --python | --check | --verify
END
  exit 2
}

project=
against=
ref=
backend=
literal=no
launch=yes
helper=
versions=no
modules=no
distribution=
tables=0
wheels=0
render=no
# Rotate validated path arguments to the end. No re-parsing, eval, path splitting
# or temporary file is needed, even when an argument contains special characters.
staged=0
while [ "$#" -gt "$staged" ]; do
  case "$1" in
    --python|--check|--verify)
      [ "$#" -eq 1 ] && [ -z "$project$against$ref$backend$distribution" ] &&
        [ "$literal" = no ] && [ "$versions" = no ] && [ "$modules" = no ] && [ "$render" = no ] && [ "$launch" = yes ] || usage
      helper="$1"
      ;;
    --no-open) [ "$launch" = yes ] || usage; launch=no ;;
    --literal-only) [ "$literal" = no ] || usage; literal=yes ;;
    --version-files) [ "$versions" = no ] || usage; versions=yes ;;
    --wheel-modules-only) [ "$modules" = no ] || usage; modules=yes ;;
    --distribution-metadata)
      [ "$#" -ge "$((staged + 2))" ] && [ -z "$distribution" ] && [ -n "$2" ] || usage
      case "$2" in
        [!a-zA-Z]*|*[!a-zA-Z0-9_]*) usage ;;
      esac
      distribution="$2"
      shift
      ;;
    --render-tables) [ "$render" = no ] || usage; render=yes ;;
    --literal-table)
      [ "$#" -ge "$((staged + 2))" ] && [ "$tables" -lt 3 ] && [ -n "$2" ] || usage
      case "$2" in
        /*|-*|..|*/../*|../*|*//*) usage ;;
        *.py) ;;
        *) usage ;;
      esac
      set -- "$@" --literal-table "$2"
      staged=$((staged + 2))
      tables=$((tables + 1))
      shift
      ;;
    --dependency-wheel)
      [ "$#" -ge "$((staged + 2))" ] && [ "$wheels" -lt 8 ] && [ -n "$2" ] || usage
      wheels=$((wheels + 1))
      case "$2" in
        /*) wheel="$2" ;;
        *) wheel="$PWD/$2" ;;
      esac
      set -- "$@" --dependency-wheel "$wheel"
      staged=$((staged + 2))
      shift
      ;;
    --backend)
      [ "$#" -ge "$((staged + 2))" ] && [ -z "$backend" ] && [ -n "$2" ] || usage
      backend="$2"
      shift
      ;;
    --project|--against)
      # Preserve the exact directory name, including spaces and trailing
      # newlines. Leave symlink checks to the snapshot reader.
      [ "$#" -ge "$((staged + 2))" ] && [ -n "$2" ] || usage
      case "$2" in
        /*) folder="$2" ;;
        *) folder="$PWD/$2" ;;
      esac
      if [ ! -d "$folder" ]; then
        echo "Pass a local Python project folder with $1." >&2
        exit 2
      fi
      if [ "$1" = --project ]; then
        [ -z "$project" ] || usage
        project="$folder"
      else
        [ -z "$against$ref" ] || usage
        against="$folder"
      fi
      shift
      ;;
    --base-ref)
      [ "$#" -ge "$((staged + 2))" ] && [ -z "$against$ref" ] && [ -n "$2" ] || usage
      ref="$2"
      shift
      ;;
    *) usage ;;
  esac
  shift
done
if [ -z "$project" ]; then
  [ -z "$against$ref$distribution" ] && [ "$versions" = no ] && [ "$staged" -eq 0 ] || usage
fi

[ "$modules" = no ] || [ "$wheels" -gt 0 ] || usage
[ "$render" = no ] || [ "$tables" -gt 0 ] || usage

CDPATH= cd -P -- "$(dirname -- "$0")"
python=""
for runtime in python3.12 python3.13 python3.11 python3.14 python3.15 \
  /opt/homebrew/bin/python3 /usr/local/bin/python3 \
  "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3.12" \
  python3
do
  if command -v "$runtime" >/dev/null 2>&1 &&
      "$runtime" -IBS -c 'import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 15))' 2>/dev/null; then
    python="$runtime"
    break
  fi
done
if [ -z "$python" ]; then
  echo "Still Broken? needs Python 3.11–3.15. Python 3.12 is recommended." >&2
  exit 1
fi
if [ "$helper" = "--python" ]; then
  exec "$python" -IBS -c 'import sys; print(sys.executable)'
fi
if [ ! -f web/dist/index.html ]; then
  echo "Build the frontend first using the setup steps in README.md." >&2
  exit 1
fi
# A local project uses its own snapshots. Historical releases verify each
# pinned wheel at execution, independently of this launcher preflight.
if [ -z "$project" ]; then
  echo "Checking local release files…"
  if ! "$python" -IBS scripts/fetch_wheels.py --verify-only >/dev/null; then
    echo "Follow the setup steps in README.md to restore missing files." >&2
    exit 1
  fi
  if ! "$python" -IBS scripts/fetch_examples.py --verify-only >/dev/null; then
    echo "Example replay needs its verified files. See scripts/fetch_examples.py in README.md." >&2
    if [ "$helper" = "--check" ]; then exit 1; fi
  fi
fi
case "$helper" in
  --check)
    "$python" -EsBS -m workbench serve --help >/dev/null
    "$python" -IBS -c 'import sys; print("Python", sys.version.split()[0], "at", sys.executable)'
    echo "Local workbench files are ready."
    exit 0
    ;;
  --verify) exec "$python" -IBS scripts/verify.py ;;
esac

set -- -EsBS -m workbench serve "$@"
if [ "$render" = yes ]; then set -- "$@" --render-tables; fi
if [ "$modules" = yes ]; then set -- "$@" --wheel-modules-only; fi
if [ "$versions" = yes ]; then set -- "$@" --version-files; fi
if [ -n "$distribution" ]; then set -- "$@" --distribution-metadata "$distribution"; fi
if [ -n "$project" ]; then set -- "$@" --project "$project"; fi
if [ -n "$against" ]; then set -- "$@" --against "$against"; fi
if [ -n "$ref" ]; then set -- "$@" "--base-ref=$ref"; fi
if [ -n "$backend" ]; then set -- "$@" "--backend=$backend"; fi
if [ "$literal" = yes ]; then set -- "$@" --literal-only; fi
if [ "$launch" = yes ]; then
  set -- "$@" --open
else
  set -- "$@" --port 0
fi
exec "$python" "$@"
