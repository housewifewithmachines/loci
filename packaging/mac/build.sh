#!/bin/sh
# Loci for a Mac, with its own Python: build.sh <folder to put it in> [arm64|x86_64]
#
# Runs on Linux, with curl. It takes the committed version. Everything else is named in runtime-<kind>.txt with its checksum.
# NOT TRIED ON A MAC YET: nobody here has one. It is not signed either; README.md says what that means for who opens it.
set -eu
[ $# -ge 1 ] || { sed -n '2,5p' "$0"; exit 2; }
HERE=$(dirname "$(readlink -f "$0")")
PROJECT=$(dirname "$(dirname "$HERE")")
OUT=$(readlink -f "$1")
KIND=${2:-arm64}
KEPT=${LOCI_DOWNLOADS:-$HOME/.cache/loci-mac}
[ -f "$HERE/runtime-$KIND.txt" ] || { printf 'build: arm64 or x86_64\n' >&2; exit 2; }
[ -z "$(git -C "$PROJECT" status --porcelain -- loci packaging)" ] || { printf 'build: commit the changes first\n' >&2; exit 1; }
COMMIT=$(git -C "$PROJECT" rev-parse --short=10 HEAD)
NUMBER=$(sed -n 's/^__version__ = "\([0-9.]*\)".*/\1/p' "$PROJECT/loci/__init__.py")
WORK=$(mktemp -d)
trap 'rm -r -- "$WORK"' EXIT
umask 022
IN="$WORK/Loci.app/Contents"
mkdir -p "$KEPT" "$IN/MacOS" "$IN/Resources/app" "$IN/Resources/site"
grep -v '^#' "$HERE/runtime-$KIND.txt" | while read -r sum address; do
  file="$KEPT/$(basename "$address")"
  [ -f "$file" ] || curl -fsSL -o "$file" "$address"
  printf '%s  %s\n' "$sum" "$file" | sha256sum -c --quiet
  case "$file" in *.whl) python3 -m zipfile -e "$file" "$IN/Resources/site" ;; *) tar -x -z -C "$IN/Resources" -f "$file" ;; esac
done
find "$IN/Resources/site" -type d \( -name tests -o -name __pycache__ \) -prune -exec rm -r -- {} +
find "$IN/Resources/site" -type f \( -name '*.pyi' -o -name '*.h' -o -name '*.a' \) -delete
git -C "$(git -C "$PROJECT" rev-parse --show-toplevel)" archive -o "$WORK/loci.tar" "HEAD:$(git -C "$PROJECT" rev-parse --show-prefix)" loci packaging/mac LICENSE.md
mkdir "$WORK/source"
tar -x -C "$WORK/source" -f "$WORK/loci.tar"
mv "$WORK/source/loci" "$IN/Resources/app/loci"
printf '%s\n' "$COMMIT" > "$IN/Resources/app/loci/BUILD"
sed "s/@NUMBER@/$NUMBER/" "$WORK/source/packaging/mac/Info.plist" > "$IN/Info.plist"
install -m 0755 "$WORK/source/packaging/mac/Loci" "$IN/MacOS/Loci"
cp "$WORK/source/packaging/mac/loci.icns" "$IN/Resources/loci.icns"
cp "$WORK/source/LICENSE.md" "$IN/Resources/LICENSE.md"
tar -c -z --owner=0 --group=0 -C "$WORK" -f "$OUT/Loci-$NUMBER-$COMMIT-mac-$KIND.tar.gz" Loci.app
printf '%s\n' "$OUT/Loci-$NUMBER-$COMMIT-mac-$KIND.tar.gz"
