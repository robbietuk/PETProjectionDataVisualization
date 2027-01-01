#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Linux installer. packaging/make_installer.py fills in the @...@ values and appends the app as a tar.gz after the
# last line, so the result is one file:  sh PETProjectionDataVisualization-...-linux-x86_64.run
set -eu

NAME="@NAME@"
TITLE="@TITLE@"
VERSION="@VERSION@"
APP_ID="@APP_ID@"
COMMAND="@COMMAND@"
PAYLOAD_LINE="@PAYLOAD_LINE@"  # empty in the small installer: the viewer has put the new version together already

usage() {
  cat <<EOF
$TITLE $VERSION installer

  sh $(basename "$0") [--prefix DIR]    install (default DIR: ~/.local, needs no root)
  sh $(basename "$0") --uninstall [--prefix DIR]
EOF
}

prefix="$HOME/.local"
action=install
while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) [ $# -ge 2 ] || { usage >&2; exit 2; }; prefix=$2; shift ;;
    --uninstall) action=uninstall ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done
case "$prefix" in /*) ;; *) prefix="$PWD/$prefix" ;; esac

app="$prefix/opt/$NAME"
link="$prefix/bin/$COMMAND"
update="$prefix/opt/.$NAME.update"  # update_install.py, staging_folder
desktop="$prefix/share/applications/$APP_ID.desktop"
icons="$prefix/share/icons/hicolor"
# pipx and uv put their own link at the same place: replace or delete only one that leads to this app
other=
if [ -L "$link" ] && ! [ "$link" -ef "$app/$NAME" ]; then
  target=$(readlink "$link")
  other="$link belongs to another installation ($target) and was left as it is"
  # a broken link to this app, whose folder was deleted or moved (a renamed home)
  case "$target" in */opt/"$NAME/$NAME") [ -e "$link" ] || other= ;; esac
fi

# replace or delete only a folder that holds this app
check() {
  [ ! -e "$app" ] || [ -x "$app/$NAME" ] ||
    { echo "$app is not an installation of $TITLE; nothing was changed" >&2; exit 1; }
}

# an update that stops before the new version is in place puts the old one back
clean_up() {
  trap '' HUP INT PIPE TERM
  if [ ! -e "$app" ] && { [ -e "$new/old" ] || [ -L "$new/old" ]; }; then
    mv "$new/old" "$app" || { echo "The old version is now in $new/old" >&2; return; }
  fi
  rm -rf "$new" || :
}

if [ "$action" = uninstall ]; then
  [ -e "$app" ] || { echo "$TITLE is not installed in $prefix" >&2; exit 1; }
  check
  [ ! -L "$link" ] || [ -n "$other" ] || rm -f "$link"
  rm -f "$desktop" "$icons"/*/apps/"$APP_ID.png"
  # the main program last: without it, a second attempt after an interruption would refuse
  [ -L "$app" ] || rm -rf "$app/_internal"
  rm -rf "$app" "$update" "$update"-*  # with a dash: not completed
  echo "Removed $TITLE from $prefix"
  [ -z "$other" ] || echo "$other"
  exit 0
fi

if [ "$(uname -m)" != "@MACHINE@" ]; then
  echo "This installer is for @MACHINE@ computers; this one is $(uname -m)." >&2
  exit 1
fi
if [ -e "$link" ] && [ ! -L "$link" ]; then
  echo "$link exists and is not a link; move it away first" >&2
  exit 1
fi

# root installs for everyone, whatever root's umask is; anyone else keeps their own
as_root=
[ "$(id -u)" -ne 0 ] || { as_root=1; umask 022; }
mkdir -p "$prefix/opt" "$prefix/bin" "$prefix/share/applications"
new=$(mktemp -d "$prefix/opt/.$NAME.XXXXXX")
trap clean_up EXIT
trap 'exit 1' HUP INT PIPE TERM
echo "Installing $TITLE $VERSION in $app"
if [ -z "$PAYLOAD_LINE" ]; then
  mv "$update" "$new/$NAME"
else
  # the files belong to whoever installs: root's tar would otherwise give them to the owner named in the archive.
  # Not tar -C, which reads a backslash in the folder's name as its own
  tail -n "+$PAYLOAD_LINE" "$0" | (cd "$new" && tar --no-same-owner -xzf -)
fi
# root's tar keeps the permissions of the build machine, and the viewer uses root's umask: either may have been strict
[ -z "$as_root" ] || chmod -R go=rX "$new/$NAME"
[ -x "$new/$NAME/$NAME" ] || { echo "The installer is damaged; download it again" >&2; exit 1; }
# unpacked completely: now replace an older version, which is deleted at the end
check
[ ! -e "$app" ] || mv "$app" "$new/old"
mv "$new/$NAME" "$app"
[ -n "$other" ] || ln -sfn "$app/$NAME" "$link"
# the characters that a menu entry reads as its own; each backslash is read twice
exec=$(printf '%s\n' "$app/$NAME" | sed -e 's/\\/\\\\\\\\/g' -e 's/["`$]/\\\\&/g' -e 's/%/%%/g')
exec="\"$exec\" %f"
# GNOME looks for the program before it reads %% as %, so it has to find another one there. "nice -n 0" changes
# nothing; "env" would take a path with = for a variable.
case "$app" in *%*) exec="nice -n 0 $exec" ;; esac
cat > "$desktop" <<EOF
[Desktop Entry]
Type=Application
Name=$TITLE
Comment=Viewer for STIR projection data
Exec=$exec
Icon=$APP_ID
StartupWMClass=$NAME
Terminal=false
Categories=Science;MedicalSoftware;
EOF
[ -z "$as_root" ] || chmod 644 "$desktop"  # one from an older installation keeps its mode
for picture in "$app/_internal/pet_projection_data_visualization/icons/"*.png; do
  [ -f "$picture" ] || continue
  size=$(basename "$picture" .png)
  # the app works without its icon, so a folder that cannot be written to does not stop the installation
  { mkdir -p "$icons/${size}x$size/apps" && cp "$picture" "$icons/${size}x$size/apps/$APP_ID.png"; } || break
done
[ ! -d "$icons" ] || touch "$icons" || :  # a desktop that keeps a list of the icons reads them again

if [ -n "$other" ]; then
  echo "$other"
  echo "Done. Start it from your applications menu, or with: $app/$NAME"
else
  echo "Done. Start it from your applications menu, or with: $link"
  case ":$PATH:" in *":$prefix/bin:"*) ;; *) echo "($prefix/bin is not on your PATH, so type the whole path)" ;; esac
fi
# folders that were there already, perhaps from an older installer that followed root's umask. They may be closed on
# purpose, so only say so.
closed() {  # folder, permission bits that others need there, the same for chmod
  [ -n "$(find "$1/." -prune ! -perm "-$2")" ] || return 0
  if [ -n "$in_home" ]; then
    echo "Other users cannot start it, because $1 is closed to them. To install it for everyone, add: --prefix /usr/local"
    in_home=told
  else
    echo "Other users cannot start it, because $1 is closed to them. To open it: chmod $3 \"$1\""
  fi
}
if [ -n "$as_root" ]; then
  folder=$(cd "$prefix" && pwd -P)
  home=$(cd "$HOME" 2>/dev/null && pwd -P) || home=/
  in_home=
  [ "$home" = / ] || case "$folder/" in "$home"/*) in_home=1 ;; esac
  while [ "$in_home" != told ]; do  # the prefix and the folders above it
    closed "$folder" 001 go+x
    [ "$folder" != / ] || break
    folder=$(dirname "$folder")
  done
  for folder in "$prefix/opt" "$prefix/bin" "$prefix/share" "$prefix/share/applications"; do
    [ "$in_home" = told ] || closed "$folder" 005 go+rx
  done
fi
# library:Debian package. Only what the app does not bring itself has to come from the system.
missing=
packages=
for entry in libEGL.so.1:libegl1 libGL.so.1:libgl1 libOpenGL.so.0:libopengl0 libxkbcommon.so.0:libxkbcommon0 \
  libfontconfig.so.1:libfontconfig1 libdbus-1.so.3:libdbus-1-3 libxcb-cursor.so.0:libxcb-cursor0; do
  lib=${entry%%:*}
  [ ! -e "$app/_internal/$lib" ] || continue
  { PATH="$PATH:/sbin:/usr/sbin" ldconfig -p 2>/dev/null || true; } | grep -q "$lib" && continue
  missing="$missing $lib"
  packages="$packages ${entry#*:}"
done
if [ -n "$missing" ]; then
  echo "These system libraries seem to be missing:$missing"
  echo "On Debian or Ubuntu: sudo apt-get install$packages"
fi
exit 0
