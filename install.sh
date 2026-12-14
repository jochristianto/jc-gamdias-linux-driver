#!/bin/sh
# Install for the current user. sudo is used only for the udev rule.
set -eu

if [ "$(id -u)" -eq 0 ]; then
    echo "Run this as your normal user, not with sudo." >&2
    exit 1
fi

src=$(cd "$(dirname "$0")" && pwd)
data=${XDG_DATA_HOME:-$HOME/.local/share}
units=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
app=$data/gamdias-display
bin=$HOME/.local/bin/gamdias-display
id=io.github.jochristianto.GamdiasDisplay
autostart=${XDG_CONFIG_HOME:-$HOME/.config}/autostart
rule=/etc/udev/rules.d/70-gamdias-display.rules

if ! /usr/bin/python3 -c 'import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1"); from gi.repository import Gtk, Adw' 2>/dev/null; then
    echo "Missing packages. Run: sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1" >&2
    exit 1
fi

# Keep "Start at login" off if it was switched off before this update.
login=yes
if [ -f "$units/gamdias-display.service" ] \
    && ! systemctl --user is-enabled --quiet gamdias-display.service; then
    login=no
fi

rm -rf "$app"
mkdir -p "$app/gamdias_display" "$(dirname "$bin")" "$units" \
    "$data/applications" "$data/icons/hicolor/scalable/apps"
cp "$src"/gamdias_display/*.py "$app/gamdias_display/"

cat > "$bin" <<WRAPPER
#!/bin/sh
PYTHONPATH="$app" exec /usr/bin/python3 -P -m gamdias_display "\$@"
WRAPPER
chmod +x "$bin"

sed "s|@BIN@|$bin|" "$src/data/$id.desktop" > "$data/applications/$id.desktop"
cp "$src/data/$id.svg" "$data/icons/hicolor/scalable/apps/"
cp "$src/data/gamdias-display.service" "$units/"
mkdir -p "$data/icons/hicolor/symbolic/apps"
cp "$src/data/$id-symbolic.svg" "$data/icons/hicolor/symbolic/apps/"

if ! cmp -s "$src/data/70-gamdias-display.rules" "$rule"; then
    echo "Installing the udev rule (needs sudo)."
    sudo install -m 644 "$src/data/70-gamdias-display.rules" "$rule"
    sudo udevadm control --reload-rules
    sudo udevadm trigger --subsystem-match=hidraw
fi

systemctl --user daemon-reload
if [ "$login" = yes ]; then
    systemctl --user enable gamdias-display.service
fi
systemctl --user restart gamdias-display.service

pkill -u "$(id -u)" -f '^[^ ]*python3[0-9.]* -P -m gamdias_display tray$' || true
if /usr/bin/python3 -c 'import gi; gi.require_version("Gtk", "3.0"); gi.require_version("AyatanaAppIndicator3", "0.1")' 2>/dev/null; then
    mkdir -p "$autostart"
    sed "s|@BIN@|$bin|" "$src/data/$id.Tray.desktop" > "$autostart/$id.Tray.desktop"
    if [ "$login" = no ]; then
        echo "Hidden=true" >> "$autostart/$id.Tray.desktop"
    fi
    if [ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]; then
        # Run it under systemd so it outlives this terminal.
        systemd-run --user --collect --quiet "$bin" tray
    fi
else
    echo "No top bar icon: sudo apt install gir1.2-ayatanaappindicator3-0.1, then run this again."
fi

echo "Installed. Open 'Gamdias Display' from the app grid."
