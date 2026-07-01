#!/bin/zsh

export PATH="/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/3.12/bin:/Library/Frameworks/Python.framework/Versions/Current/bin:/usr/bin:/bin:/usr/sbin:/sbin"

SELF="${0:A}"
RES_DIR="${SELF:h}"
APP_BUNDLE="${RES_DIR:h:h}"
PROJECT_DIR="${APP_BUNDLE:h}"
APP_DIR="$PROJECT_DIR/Universal Converter"
URL="http://127.0.0.1:5050"

cd "$APP_DIR" || {
  echo "Universal Converter Ordner nicht gefunden:"
  echo "$APP_DIR"
  echo
  read -k 1 "?Taste druecken zum Schliessen..."
  exit 1
}

PYTHON="$(command -v python3)"
if [[ -z "$PYTHON" ]]; then
  echo "python3 wurde nicht gefunden."
  echo "Bitte Python installieren oder PATH im Starter anpassen."
  echo
  read -k 1 "?Taste druecken zum Schliessen..."
  exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg wurde nicht gefunden."
  echo "Bitte ffmpeg installieren, sonst kann Universal Converter keine Videos umwandeln."
  echo
  read -k 1 "?Taste druecken zum Schliessen..."
  exit 1
fi

if /usr/sbin/lsof -nP -iTCP:5050 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Universal Converter laeuft bereits:"
  echo "$URL"
  /usr/bin/open "$URL"
  echo
  read -k 1 "?Taste druecken zum Schliessen..."
  exit 0
fi

echo "Starte Universal Converter..."
echo "Adresse: $URL"
echo
echo "Zum Beenden dieses Fensters Ctrl-C druecken."
echo

"$PYTHON" app.py

echo
echo "Universal Converter wurde beendet."
read -k 1 "?Taste druecken zum Schliessen..."
