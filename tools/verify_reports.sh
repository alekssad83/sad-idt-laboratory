#!/bin/bash
# Check reports made on macOS with "lab verify" on another machine.
# With an argument: use that local .tar.gz instead of downloading.
set -u
umask 022
W=$(mktemp -d "$HOME/verify.XXXXXX")
if [ $# -gt 0 ]; then cp "$1" "$W/"; else
  for kind in standalone setup-python; do
    gh run download "$GITHUB_RUN_ID" -R "$GITHUB_REPOSITORY" -n "lab-$kind" -D "$W" || echo "no results: $kind"
  done
fi
python3 -m venv "$W/venv"
cp -R idt-lab "$W/source"
"$W/venv/bin/python" -m pip install --quiet -r addon/requirements.txt && "$W/venv/bin/python" -m pip install --quiet --no-deps "$W/source" || exit 2
total=0; failed=0
for archive in "$W"/*.tar.gz; do
  [ -f "$archive" ] || continue
  folder="$W/$(basename "$archive" .tar.gz)"; mkdir "$folder"; tar -xzf "$archive" -C "$folder"
  for report in "$folder"/out/suite/*/report; do
    [ -d "$report" ] || continue
    total=$((total+1))
    "$W/venv/bin/lab" verify "$report" > "$W/answer.txt" 2>&1 || { failed=$((failed+1)); echo "FAIL $report"; cat "$W/answer.txt"; }
  done
done
# A changed report must be refused.
sample=$(ls -d "$W"/lab-*/out/suite/CRD-L1-01/report 2>/dev/null | head -1)
tamper=NOT_TESTED
if [ -n "$sample" ]; then
  chmod u+w "$sample/result.json"; printf ' ' >> "$sample/result.json"
  if "$W/venv/bin/lab" verify "$sample" > /dev/null 2>&1; then tamper=ACCEPTED; else tamper=REFUSED; fi
fi
echo "REPORTS=$total FAILED=$failed CHANGED_REPORT=$tamper"
[ "$total" -gt 0 ] && [ "$failed" -eq 0 ] && [ "$tamper" = REFUSED ]
