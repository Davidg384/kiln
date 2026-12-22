#!/bin/sh
# Sets up Kiln: creates its Python environment in .venv and offers a desktop shortcut.
set -u

KILN_DIR=$(cd "$(dirname "$0")" && pwd)
VENV_PYTHON="$KILN_DIR/.venv/bin/python"
KILN_LAUNCHER="$KILN_DIR/.venv/bin/kiln"

find_python() {
    for candidate in python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 &&
            "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
            echo "$candidate"
            return 0
        fi
    done
    return 1
}

set_up_environment() {
    if [ ! -x "$VENV_PYTHON" ]; then
        if ! python=$(find_python); then
            echo
            echo "ERROR: Python 3.11 or newer is required, but it was not found."
            echo "Install it with your package manager (for example: sudo apt install python3),"
            echo "with Homebrew on macOS (brew install python), or from"
            echo "https://www.python.org/downloads/, then run this installer again."
            return 1
        fi
        echo "Creating Kiln's Python environment in $KILN_DIR/.venv..."
        if ! "$python" -m venv "$KILN_DIR/.venv"; then
            echo "ERROR: Could not create the Python environment."
            echo "On Debian and Ubuntu, install the venv module first: sudo apt install python3-venv"
            rm -rf "$KILN_DIR/.venv"
            return 1
        fi
    fi
    echo "Installing Kiln and its dependencies. This can take a few minutes..."
    if ! "$VENV_PYTHON" -m pip install --disable-pip-version-check --quiet -e "$KILN_DIR"; then
        echo "ERROR: Could not install Kiln's dependencies. See the messages above."
        return 1
    fi
    echo "Kiln is installed."
}

desktop_folder() {
    if command -v xdg-user-dir >/dev/null 2>&1; then
        xdg-user-dir DESKTOP
    else
        echo "$HOME/Desktop"
    fi
}

create_linux_shortcut() {
    desktop=$(desktop_folder)
    mkdir -p "$desktop"
    shortcut="$desktop/kiln.desktop"
    cat >"$shortcut" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Kiln
Comment=Kiln video converter
Exec="$KILN_DIR/start-kiln.sh"
Icon=$KILN_DIR/packaging/icons/kiln.png
Terminal=false
Categories=AudioVideo;Video;
DESKTOP
    chmod +x "$shortcut"
    # GNOME only starts desktop launchers that are marked as trusted.
    if command -v gio >/dev/null 2>&1; then
        gio set "$shortcut" metadata::trusted true >/dev/null 2>&1 || true
    fi
    echo "Created $shortcut"
}

create_macos_shortcut() {
    app="$HOME/Desktop/Kiln.app"
    rm -rf "$app"
    osacompile -o "$app" \
        -e "do shell script quoted form of \"$KILN_DIR/start-kiln.sh\" & \" >/dev/null 2>&1 &\"" ||
        return 1
    cp "$KILN_DIR/packaging/icons/kiln.icns" "$app/Contents/Resources/applet.icns"
    touch "$app"
    echo "Created $app"
}

offer_shortcut() {
    echo
    printf "Create a desktop shortcut? [Y/n] "
    read -r answer || answer=n
    case "$answer" in
        [Nn]*) return 0 ;;
    esac
    case "$(uname -s)" in
        Darwin) create_macos_shortcut ;;
        *) create_linux_shortcut ;;
    esac || echo "ERROR: Could not create the desktop shortcut."
}

if [ -x "$KILN_LAUNCHER" ]; then
    echo "Kiln's Python environment is already set up in $KILN_DIR/.venv."
else
    set_up_environment || exit 1
fi
offer_shortcut
echo
echo "Start Kiln with ./start-kiln.sh or the desktop shortcut."
