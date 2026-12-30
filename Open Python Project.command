#!/bin/sh
# Finder opens a source picker. Explicit arguments use the same CLI as the main launcher.
set -eu
launcher="$(dirname -- "$0")/Launch Still Broken.command"
if [ "$#" -gt 0 ]; then
  exec /bin/sh "$launcher" "$@"
fi
if [ ! -x /usr/bin/osascript ]; then
  echo "Use sh './Launch Still Broken.command' --project PATH instead of the macOS folder picker." >&2
  exit 2
fi

mode=$(/usr/bin/osascript <<'APPLE'
set choices to {"Last Git commit → working tree", "One checkout only", "Two local checkouts"}
set picked to choose from list choices with title "Still Broken?" with prompt "What would you like to inspect?" default items {item 1 of choices} OK button name "Choose folder…"
if picked is false then return ""
if item 1 of picked is item 1 of choices then return "git"
if item 1 of picked is item 2 of choices then return "one"
return "pair"
APPLE
)
[ -n "$mode" ] || exit 0

choose_checkout() {
  /usr/bin/osascript - "$1" <<'APPLE'
on run argv
    try
        set selectedFolder to choose folder with prompt (item 1 of argv)
        return POSIX path of selectedFolder
    on error number -128
        return ""
    end try
end run
APPLE
}

case "$mode" in
  git) prompt="Select the root of a local Git checkout with a .git directory." ;;
  one) prompt="Select a Python project or package folder." ;;
  pair) prompt="Select the first Python checkout (before)." ;;
  *) exit 2 ;;
esac
project=$(choose_checkout "$prompt")
[ -n "$project" ] || exit 0
set -- --project "$project"
if [ "$mode" = git ]; then
  set -- "$@" --base-ref HEAD
elif [ "$mode" = pair ]; then
  other=$(choose_checkout "Select the second Python checkout (after).")
  [ -n "$other" ] || exit 0
  set -- "$@" --against "$other"
fi
exec /bin/sh "$launcher" "$@"
