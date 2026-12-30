#!/bin/sh
# One file to install Loci on Ubuntu or Debian, with everything it needs: deb.sh <folder to put it in>
#
# It takes the committed version. apt brings the packages of the add-ons; leaving out the recommended ones breaks nothing.
set -eu
[ $# = 1 ] || { sed -n '2,4p' "$0"; exit 2; }
HERE=$(dirname "$(readlink -f "$0")")
PROJECT=$(dirname "$HERE")
OUT=$(readlink -f "$1")
[ -z "$(git -C "$PROJECT" status --porcelain -- loci desktop packaging)" ] || { printf 'deb: commit the changes first\n' >&2; exit 1; }
COMMIT=$(git -C "$PROJECT" rev-parse --short=10 HEAD)
NUMBER=$(sed -n 's/^__version__ = "\([0-9.]*\)".*/\1/p' "$PROJECT/loci/__init__.py")
DATE=$(git -C "$PROJECT" show -s --format=%cd --date=format:%Y%m%d%H%M HEAD)
VERSION="$NUMBER+$DATE.$COMMIT"
WORK=$(mktemp -d)
trap 'rm -r -- "$WORK"' EXIT
umask 022
TREE="$WORK/loci"
mkdir -p "$TREE/DEBIAN" "$TREE/usr/lib/loci/desktop" "$TREE/usr/bin" "$TREE/usr/lib/systemd/user" "$TREE/usr/share/applications" \
  "$TREE/usr/share/icons/hicolor/scalable/apps" "$TREE/usr/share/doc/loci"
git -C "$(git -C "$PROJECT" rev-parse --show-toplevel)" archive -o "$WORK/loci.tar" "HEAD:$(git -C "$PROJECT" rev-parse --show-prefix)" loci desktop packaging/deb README.md CHANGELOG.md THIRD-PARTY.md LICENSE.md
mkdir "$WORK/source"
tar -x -C "$WORK/source" -f "$WORK/loci.tar"
cp -r "$WORK/source/loci" "$TREE/usr/lib/loci/loci"
printf '%s\n' "$COMMIT" > "$TREE/usr/lib/loci/loci/BUILD"
install -m 0755 "$WORK/source/desktop/loci-window" "$TREE/usr/lib/loci/desktop/loci-window"
install -m 0755 "$WORK/source/packaging/deb/loci" "$TREE/usr/bin/loci"
install -m 0644 "$WORK/source/packaging/deb/loci.service" "$TREE/usr/lib/systemd/user/loci.service"
install -m 0644 "$WORK/source/packaging/deb/loci.socket" "$TREE/usr/lib/systemd/user/loci.socket"
sed 's/^Exec=.*/Exec=loci open/' "$WORK/source/desktop/loci-window.desktop" > "$TREE/usr/share/applications/loci-window.desktop"
install -m 0644 "$WORK/source/desktop/loci.svg" "$TREE/usr/share/icons/hicolor/scalable/apps/loci.svg"
install -m 0644 "$WORK/source/README.md" "$WORK/source/CHANGELOG.md" "$WORK/source/THIRD-PARTY.md" "$TREE/usr/share/doc/loci/"
install -m 0644 "$WORK/source/LICENSE.md" "$TREE/usr/share/doc/loci/copyright"
install -m 0755 "$WORK/source/packaging/deb/postrm" "$TREE/DEBIAN/postrm"
cat > "$TREE/DEBIAN/control" <<CONTROL
Package: loci
Version: $VERSION
Architecture: all
Section: utils
Priority: optional
Maintainer: Loci <loci@localhost>
Installed-Size: $(du -sk "$TREE/usr" | cut -f1)
Depends: python3 (>= 3.12), systemd
Recommends: python3-gi, gir1.2-webkit2-4.1, gir1.2-gtk-3.0, python3-pil, poppler-utils, util-linux, python3-gi-cairo, gir1.2-pango-1.0, python3-markdown-it, python3-pygments, fonts-linuxlibertine, fonts-noto-mono, fonts-noto-color-emoji, python3-numpy, python3-cryptography
Description: Your files remember
 Loci shows your own folders in a window or a browser, and finds things by
 what you still know of them. Your files stay where they are. There is no
 account and no cloud. The first time, it asks which folders it may see.
CONTROL
dpkg-deb --root-owner-group -Zxz --build "$TREE" "$OUT/loci_${VERSION}_all.deb" >/dev/null
printf '%s\n' "$OUT/loci_${VERSION}_all.deb"
