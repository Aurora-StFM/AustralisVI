#!/usr/bin/env bash
# Puts AustralisVI in the applications menu (and so in Steam's "Add a Non-Steam Game" list): its icon,
# and an entry that starts the launcher of the clone this script is in. Run it again after moving the
# clone. --remove takes both out again.
#
#   ~/AustralisVI/linux/menu-entry.sh
set -euo pipefail
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
apps="$data/applications"
icons="$data/icons/hicolor/scalable/apps"
if [[ "${1:-}" == --remove ]]; then
    rm -f "$apps/australisvi.desktop" "$icons/australisvi.svg"
    echo "AustralisVI is out of the applications menu."
    exit 0
fi
mkdir -p "$apps" "$icons"
# The icon by name, in the user's own icon theme folder: the menu, the window and Steam find it there.
cp "$here/launcher/australisvi.svg" "$icons/australisvi.svg"
# The entry: linux/australisvi.desktop, with Exec pointing at this clone's launcher.
while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == Exec=* ]]; then printf 'Exec="%s"\n' "$here/valhalla.sh"; else printf '%s\n' "$line"; fi
done < "$here/australisvi.desktop" > "$apps/australisvi.desktop"
chmod 644 "$apps/australisvi.desktop"
# The menus read it at once mostly; these make sure (each only where it is installed).
command -v update-desktop-database >/dev/null && update-desktop-database -q "$apps" 2>/dev/null || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$data/icons/hicolor" 2>/dev/null || true
echo "AustralisVI is in your applications menu: $apps/australisvi.desktop"
