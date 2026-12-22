#!/bin/bash
# Install Laboratory 1.0 into a NEW folder and create its runtime profile.
# Publication add-on; not part of the code at commit 52862fe.
# Usage: bash addon/setup_lab.sh PYTHON3.12 ABSOLUTE_NEW_FOLDER
set -eu
umask 022
PY=${1:?first argument: path to Python 3.12}
NEW=${2:?second argument: absolute path of a new folder}
HERE=$(cd "$(dirname "$0")/.." && pwd -P)
case "$NEW" in /*) ;; *) echo "STOP: the folder path must be absolute" >&2; exit 2 ;; esac
if [ -e "$NEW" ] || [ -L "$NEW" ]; then echo "STOP: $NEW already exists" >&2; exit 2; fi
mkdir "$NEW"
NEW=$(cd "$NEW" && pwd -P)
"$PY" -m venv --copies "$NEW/venv"
V="$NEW/venv/bin/python"
# Build from a copy, so that the published source folder stays untouched.
cp -R "$HERE/idt-lab" "$NEW/build-source"
"$V" -m pip wheel --quiet --no-deps --wheel-dir "$NEW/wheel" "$NEW/build-source"
"$V" -m pip install --quiet --no-compile -r "$HERE/addon/requirements.txt"
"$V" -m pip install --quiet --no-compile --no-deps "$NEW"/wheel/idt_lab-0.1.0-*.whl
"$V" -I -B "$HERE/addon/make_runtime_profile.py" --wheel "$NEW"/wheel/idt_lab-0.1.0-*.whl
cat > "$NEW/lab" <<'WRAP'
#!/bin/bash
# Start Laboratory 1.0 without writing Python cache files (it refuses them).
D=$(cd "$(dirname "$0")" && pwd -P)
export PYTHONDONTWRITEBYTECODE=1
exec "$D/venv/bin/python" -B "$D/venv/bin/lab" "$@"
WRAP
chmod 755 "$NEW/lab"
echo "READY: $NEW/lab run JOB.json --report-root ABSOLUTE_NEW_FOLDER"
