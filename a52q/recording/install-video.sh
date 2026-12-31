#!/bin/bash
# Install only the desktop app in the logged-in user's home. No root required.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
[[ $(id -u) != 0 && $HOME =~ ^/[a-zA-Z0-9._/-]+$ ]] || {
    echo 'Use a regular account with a simple absolute home path.' >&2
    exit 1
}
dest=$HOME/.local/lib/a52-video
apps=$HOME/.local/share/applications
desktop=$apps/org.a52q.Video.desktop
mkdir -p "$HOME/.local/lib" "$apps"
if [[ -e $desktop || -L $desktop ]]; then
    echo "$desktop already exists" >&2
    exit 1
fi
mkdir "$dest"
trap 'rm -f "$dest"/{super_slow.py,beauty.py,camera_view.py,filters.py,finder.py,level.py,place.py,pro.py,scene.py,a52_video.py,recorder.py,video_snap.py,frames.py,single_take.py,frame_picker.py,gst_run.py,microphone.py,hfr.py,a52-record,media_review.py,gyro_record.py,white_balance.py,entry}; rmdir "$dest"' ERR
install -m 700 a52_video.py a52-record "$dest"
install -m 600 ../photos/{beauty,camera_view,filters,finder,level,place,pro,scene}.py recorder.py video_snap.py frames.py single_take.py frame_picker.py hfr.py super_slow.py gst_run.py microphone.py media_review.py gyro_record.py white_balance.py "$dest"
sed "s|^Exec=.*|Exec=$dest/a52_video.py|" org.a52q.Video.desktop >"$dest/entry"
ln "$dest/entry" "$desktop"
trap - ERR
rm "$dest/entry"
printf 'Installed A52 Video in %s\n' "$dest"
