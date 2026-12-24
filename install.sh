#!/bin/sh
# Installs JARVIS on Linux or macOS. There it has no control over the desktop; everything else works.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
target="${XDG_DATA_HOME:-$HOME/.local/share}/jarvis-app"
extras="${1:-voice,browser,security}"
python=""
for name in python3.12 python3.13 python3.11 python3; do
  if command -v "$name" >/dev/null 2>&1 && "$name" -c 'import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 13))'; then python=$name; break; fi
done
[ -n "$python" ] || { echo "Python 3.11, 3.12 or 3.13 is needed." >&2; exit 1; }
command -v npm >/dev/null 2>&1 || { echo "Node.js 22.12 or newer is needed to build the control panel (nodejs.org)." >&2; exit 1; }
echo "Building the control panel"
(cd "$here/ui" && npm ci --no-audit --no-fund --silent && npm run build --silent)
echo "Installing into $target"
[ -x "$target/bin/python" ] || "$python" -m venv "$target"
"$target/bin/python" -m pip install --quiet --upgrade pip
if [ "$extras" = "none" ]; then "$target/bin/python" -m pip install --quiet --upgrade "$here"; else "$target/bin/python" -m pip install --quiet --upgrade "$here[$extras]"; fi
"$target/bin/python" -m pip install --quiet --force-reinstall --no-deps "$here"
mkdir -p "$HOME/.local/bin"
ln -sf "$target/bin/jarvis" "$HOME/.local/bin/jarvis"
echo "Done. Start it with: jarvis start"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Add $HOME/.local/bin to your PATH, or call $HOME/.local/bin/jarvis" ;; esac
