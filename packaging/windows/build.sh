#!/bin/sh
# One file to install Loci on Windows, with its own Python: build.sh <folder to put it in>
#
# Runs on Linux, with docker and curl. It takes the committed version of Loci. Everything else is named in runtime.txt with its
# checksum, is fetched once, and kept in LOCI_DOWNLOADS (~/.cache/loci-windows).
set -eu
[ $# = 1 ] || { sed -n '2,5p' "$0"; exit 2; }
HERE=$(dirname "$(readlink -f "$0")")
PROJECT=$(dirname "$(dirname "$HERE")")
OUT=$(readlink -f "$1")
KEPT=${LOCI_DOWNLOADS:-$HOME/.cache/loci-windows}
[ -z "$(git -C "$PROJECT" status --porcelain -- loci packaging)" ] || { printf 'build: commit the changes first\n' >&2; exit 1; }
COMMIT=$(git -C "$PROJECT" rev-parse --short=10 HEAD)
NUMBER=$(sed -n 's/^__version__ = "\([0-9.]*\)".*/\1/p' "$PROJECT/loci/__init__.py")
WORK=$(mktemp -d)
trap 'rm -r -- "$WORK"' EXIT
mkdir -p "$KEPT" "$WORK/tree/python/site" "$WORK/tree/app"
grep -v '^#' "$HERE/runtime.txt" | while read -r sum address; do
  file="$KEPT/$(basename "$address")"
  [ -f "$file" ] || curl -fsSL -o "$file" "$address"
  printf '%s  %s\n' "$sum" "$file" | sha256sum -c --quiet
  case "$file" in *.whl) place=python/site ;; *) place=python ;; esac
  python3 -m zipfile -e "$file" "$WORK/tree/$place"
done
# Nothing that only a maker of these packages needs.
find "$WORK/tree/python/site" -type d \( -name tests -o -name __pycache__ \) -prune -exec rm -r -- {} +
find "$WORK/tree/python/site" -type f \( -name '*.pyi' -o -name '*.lib' -o -name '*.h' \) -delete
printf 'python314.zip\r\n.\r\nsite\r\n..\\app\r\n' > "$WORK/tree/python/python314._pth"
git -C "$(git -C "$PROJECT" rev-parse --show-toplevel)" archive -o "$WORK/loci.tar" "HEAD:$(git -C "$PROJECT" rev-parse --show-prefix)" loci packaging/windows LICENSE.md
tar -x -C "$WORK" -f "$WORK/loci.tar"
mv "$WORK/loci" "$WORK/tree/app/loci"
printf '%s\n' "$COMMIT" > "$WORK/tree/app/loci/BUILD"
cp "$WORK/packaging/windows/loci.ico" "$WORK/tree/loci.ico"
{ cat "$WORK/LICENSE.md"; printf '\n\n======== Python ========\n\n'; cat "$WORK/tree/python/LICENSE.txt"; find "$WORK/tree/python/site" -path '*dist-info*' -type f \( -iname 'LICENSE*' -o -iname 'COPYING*' \) | sort | while read -r file; do
  printf '\n\n======== %s ========\n\n' "${file#"$WORK/tree/python/site/"}"; cat "$file"; done; } > "$WORK/tree/LICENSES.txt"
cp "$WORK/packaging/windows/loci.nsi" "$WORK/packaging/windows/loci.ico" "$WORK/packaging/windows/side.bmp" "$WORK/"
SIZE=$(du -sk "$WORK/tree" | cut -f1)
docker image inspect loci-nsis >/dev/null 2>&1 || printf 'FROM debian:13\nRUN apt-get update && apt-get install -y --no-install-recommends nsis && rm -rf /var/lib/apt/lists/*\n' | docker build -q -t loci-nsis - >/dev/null
docker run --rm --network none -u "$(id -u):$(id -g)" -v "$WORK:/work" -w /work loci-nsis makensis -V2 -DOUT="/work/Loci-$NUMBER.exe" -DTREE=/work/tree -DVERSION="$NUMBER+$COMMIT" -DNUMBER="$NUMBER" -DSIZE="$SIZE" loci.nsi
mv "$WORK/Loci-$NUMBER.exe" "$OUT/Loci-$NUMBER-$COMMIT.exe"
printf '%s\n' "$OUT/Loci-$NUMBER-$COMMIT.exe"
