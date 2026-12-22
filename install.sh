#!/bin/sh
# Sets up Kiln: creates its Python environment in .venv, installs the programs it uses
# when they are missing, and offers a desktop shortcut.
set -u

KILN_DIR=$(cd "$(dirname "$0")" && pwd)
VENV_PYTHON="$KILN_DIR/.venv/bin/python"
KILN_LAUNCHER="$KILN_DIR/.venv/bin/kiln"

ask() {
    printf "%s [Y/n] " "$1"
    read -r answer || answer=n
    case "$answer" in
        [Nn]*) return 1 ;;
    esac
    return 0
}

as_root() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
    elif command -v sudo >/dev/null 2>&1; then
        sudo "$@"
    else
        echo "ERROR: Installing needs root, and sudo was not found."
        return 1
    fi
}

# Installs packages named per package manager: install_packages APT DNF PACMAN BREW
install_packages() {
    if command -v brew >/dev/null 2>&1 && [ -n "$4" ]; then
        brew install $4
    elif command -v apt-get >/dev/null 2>&1 && [ -n "$1" ]; then
        as_root apt-get update && as_root apt-get install -y $1
    elif command -v dnf >/dev/null 2>&1 && [ -n "$2" ]; then
        as_root dnf install -y $2
    elif command -v pacman >/dev/null 2>&1 && [ -n "$3" ]; then
        as_root pacman -S --needed --noconfirm $3
    else
        return 1
    fi
}

offer_python() {
    echo
    echo "Python 3.11 or newer was not found."
    ask "Install Python now?" || return 1
    install_packages "python3 python3-venv" python3 python python
}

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
        if ! python=$(find_python) && { ! offer_python || ! python=$(find_python); }; then
            echo
            echo "ERROR: Python 3.11 or newer is required, but it was not found."
            echo "Install it with your package manager (for example: sudo apt install python3),"
            echo "with Homebrew on macOS (brew install python), or from"
            echo "https://www.python.org/downloads/, then run this installer again."
            return 1
        fi
        echo "Creating Kiln's Python environment in $KILN_DIR/.venv..."
        if ! "$python" -m venv "$KILN_DIR/.venv"; then
            rm -rf "$KILN_DIR/.venv"
            # Debian and Ubuntu ship Python without its venv module.
            if ! command -v apt-get >/dev/null 2>&1 ||
                ! ask "Python's venv module is missing. Install python3-venv now?" ||
                ! install_packages python3-venv "" "" "" ||
                ! "$python" -m venv "$KILN_DIR/.venv"; then
                echo "ERROR: Could not create the Python environment."
                echo "On Debian and Ubuntu, install the venv module first: sudo apt install python3-venv"
                rm -rf "$KILN_DIR/.venv"
                return 1
            fi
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
    ask "Create a desktop shortcut?" || return 0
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
"$VENV_PYTHON" "$KILN_DIR/packaging/install_tools.py"
offer_shortcut
echo
echo "Start Kiln with ./start-kiln.sh or the desktop shortcut."
