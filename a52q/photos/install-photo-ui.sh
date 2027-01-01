#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
umask 077
cd "$(dirname "$0")"
[[ $(id -u) != 0 && $HOME =~ ^/[a-zA-Z0-9._/-]+$ ]]
test -x "$HOME/.local/bin/a52-photo"
dest=$HOME/.local/lib/a52-photo-ui
desktop=$HOME/.local/share/applications/org.a52q.Photo.desktop
mkdir -p "${desktop%/*}" "${dest%/*}"
mkdir "$dest"
trap 'rm -f -- "$dest"/{a52_photo.py,my_filter.py,scan.py,locked.py,scene.py,suggest.py,voice.py,photo_session.py,beauty.py,qr.py,camera_view.py,filters.py,finder.py,clip.py,gif.py,heif.py,level.py,mark.py,jpeg_encoder.py,portrait.py,a52-photo,place.py,pro.py,white_balance.py,panorama.py,libpanorama.so,gst_run.py,microphone.py,media_review.py,org.a52q.Photo.desktop}; rmdir "$dest"' EXIT
if [[ -f libpanorama.so ]]; then
    install -m600 libpanorama.so "$dest"
fi
install -m700 a52_photo.py "$dest"
install -m600 photo_session.py my_filter.py scan.py locked.py scene.py suggest.py voice.py beauty.py qr.py camera_view.py filters.py finder.py clip.py gif.py heif.py level.py mark.py jpeg_encoder.py place.py portrait.py panorama.py a52-photo pro.py ../recording/{gst_run,microphone,media_review,white_balance}.py "$dest"
entry=$dest/org.a52q.Photo.desktop
sed "s|^Exec=a52-photo-ui|Exec=$dest/a52_photo.py|" org.a52q.Photo.desktop > "$entry"
desktop-file-validate "$entry"
ln -T "$entry" "$desktop"
trap - EXIT
rm "$entry"
