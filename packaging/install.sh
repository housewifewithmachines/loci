#!/bin/sh
# Install one commit of Loci next to the previous one and switch over: install.sh <instance file> [commit]
#
# The instance file says where this installation lives (packaging/instance.example). Every version gets its own folder and
# `current` points to the one in use, so going back is the same command with the previous commit. After the switch the
# running service has to answer with exactly this version; if it does not, the previous one is put back.
# Configuration, state and files are not touched.
set -eu
[ $# -ge 1 ] || { sed -n '2,8p' "$0"; exit 2; }
PROJECT=$(dirname "$(dirname "$(readlink -f "$0")")")
APP_DIR='' SERVICE='' HEALTH_URL='' HEALTH_HOST='' SUDO='sudo' KEEP=5
. "$(readlink -f "$1")"
for name in APP_DIR SERVICE HEALTH_URL HEALTH_HOST; do
  eval "[ -n \"\$$name\" ]" || { printf 'install: %s is missing in %s\n' "$name" "$1" >&2; exit 2; }
done
COMMIT=$(git -C "$PROJECT" rev-parse --verify --short=10 "${2:-HEAD}^{commit}")
PREFIX=$(git -C "$PROJECT" rev-parse --show-prefix)
REPOSITORY=$(git -C "$PROJECT" rev-parse --show-toplevel)
RELEASE="$APP_DIR/releases/$COMMIT"
if [ -z "${2:-}" ]; then
  [ -z "$(git -C "$PROJECT" status --porcelain -- loci)" ] || { printf 'install: commit the changes in loci/ first\n' >&2; exit 1; }
  sh "$PROJECT/bin/check" >/dev/null 2>&1 || { printf 'install: bin/check is not green; nothing was installed\n' >&2; exit 1; }
fi

if [ ! -d "$RELEASE" ]; then
  mkdir -p "$RELEASE.new"
  git -C "$REPOSITORY" archive -o "$RELEASE.new/loci.tar" "$COMMIT:$PREFIX" loci
  tar -x -C "$RELEASE.new" -f "$RELEASE.new/loci.tar"
  rm "$RELEASE.new/loci.tar"
  printf '%s\n' "$COMMIT" > "$RELEASE.new/loci/BUILD"
  mv "$RELEASE.new" "$RELEASE"
fi
PREVIOUS=$(readlink "$APP_DIR/current" 2>/dev/null || true)

switch() {
  ln -s "$1" "$APP_DIR/current.new"
  mv -T "$APP_DIR/current.new" "$APP_DIR/current"
  $SUDO systemctl restart "$SERVICE"
}
answers() {
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    if curl -fsS -H "Host: $HEALTH_HOST" "$HEALTH_URL" 2>/dev/null | grep -q "\"version\":\"[^\"]*+$1\""; then return 0; fi
    sleep 1
  done
  return 1
}

switch "releases/$COMMIT"
if answers "$COMMIT"; then
  printf 'Loci %s is running as %s.\n' "$COMMIT" "$SERVICE"
else
  printf 'install: %s does not answer with version %s\n' "$SERVICE" "$COMMIT" >&2
  if [ -n "$PREVIOUS" ]; then
    switch "$PREVIOUS"
    answers "${PREVIOUS##*/}" && printf 'install: the previous version is running again\n' >&2
  fi
  exit 1
fi
# Keep the last few versions to go back to.
ls -1t "$APP_DIR/releases" | tail -n "+$((KEEP + 1))" | while read -r old; do
  [ "releases/$old" = "$PREVIOUS" ] || rm -r -- "$APP_DIR/releases/$old"
done
