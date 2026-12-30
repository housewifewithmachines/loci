#!/bin/sh
# Put the program of the witness where only root can change it: install-witness.sh [commit]
#
# An honest log needs a keeper that nobody else can rewrite, so it does not run from the folder of Loci. The log itself
# (/var/lib/loci-witness) is not touched. The two units are beside this file; copy them once, and name the user of Loci
# in SocketUser.
set -eu
PROJECT=$(dirname "$(dirname "$(readlink -f "$0")")")
TARGET=/usr/local/lib/loci-witness/loci
COMMIT=$(git -C "$PROJECT" rev-parse --verify --short=10 "${1:-HEAD}^{commit}")
PREFIX=$(git -C "$PROJECT" rev-parse --show-prefix)
WORK=$(mktemp -d)
trap 'rm -r -- "$WORK"' EXIT
for name in __init__ ledger witness; do
  git -C "$PROJECT" show "$COMMIT:${PREFIX}loci/$name.py" > "$WORK/$name.py"
done
sudo install -d -o root -g root -m 755 "$(dirname "$TARGET")" "$TARGET"
for name in __init__ ledger witness; do
  sudo install -o root -g root -m 644 "$WORK/$name.py" "$TARGET/$name.py"
done
if systemctl is-active --quiet loci-witness.service; then sudo systemctl restart loci-witness.service; fi
printf 'The witness is %s, in %s.\n' "$COMMIT" "$TARGET"
