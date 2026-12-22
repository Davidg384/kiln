#!/bin/sh
# Starts Kiln from its Python environment, offering to run the installer if it isn't set up.
set -u

KILN_DIR=$(cd "$(dirname "$0")" && pwd)
KILN_LAUNCHER="$KILN_DIR/.venv/bin/kiln"
NOT_SET_UP="Kiln's Python environment is not set up. Run install.sh once to create it."

show_error_without_terminal() {
    if [ "$(uname -s)" = Darwin ]; then
        osascript -e "display alert \"Kiln\" message \"$NOT_SET_UP\" as critical" >/dev/null 2>&1
    elif command -v zenity >/dev/null 2>&1; then
        zenity --error --title=Kiln --text="$NOT_SET_UP" >/dev/null 2>&1
    elif command -v notify-send >/dev/null 2>&1; then
        notify-send Kiln "$NOT_SET_UP"
    fi
}

if [ ! -x "$KILN_LAUNCHER" ]; then
    echo "ERROR: $NOT_SET_UP" >&2
    if [ ! -t 0 ]; then
        show_error_without_terminal
        exit 1
    fi
    printf "Run the installer now? [Y/n] "
    read -r answer || answer=n
    case "$answer" in
        [Nn]*) exit 1 ;;
    esac
    "$KILN_DIR/install.sh" || exit 1
    [ -x "$KILN_LAUNCHER" ] || exit 1
fi

exec "$KILN_LAUNCHER" "$@"
