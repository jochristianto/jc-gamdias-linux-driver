#!/bin/sh
# Remove the app. Settings in ~/.config/gamdias-display are kept.
set -eu

data=${XDG_DATA_HOME:-$HOME/.local/share}
units=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
id=io.github.jochristianto.GamdiasDisplay

systemctl --user disable --now gamdias-display.service 2>/dev/null || true
pkill -u "$(id -u)" -f '^[^ ]*python3[0-9.]* -P -m gamdias_display tray$' || true
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/$id.Tray.desktop" \
    "$data/icons/hicolor/symbolic/apps/$id-symbolic.svg"
rm -f "$units/gamdias-display.service" "$HOME/.local/bin/gamdias-display" \
    "$data/applications/$id.desktop" "$data/icons/hicolor/scalable/apps/$id.svg"
rm -rf "$data/gamdias-display"
systemctl --user daemon-reload
sudo rm -f /etc/udev/rules.d/70-gamdias-display.rules
sudo udevadm control --reload-rules

echo "Removed."
