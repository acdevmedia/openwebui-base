#!/usr/bin/env bash
# Syntax checks for every script and config file. No services are started.
set -euo pipefail
cd "$(dirname "$0")/.."
mapfile -t sh < <(find scripts tests -name '*.sh'; grep -rlE '^#!/command/with-contenv bash' rootfs)
for f in "${sh[@]}"; do bash -n "$f"; done
echo "bash -n: ${#sh[@]} files OK"
if command -v shellcheck >/dev/null; then
  shellcheck -S warning -e SC1090,SC1091 --shell=bash "${sh[@]}"
  echo "shellcheck OK"
else
  echo "SKIPPED shellcheck (not installed)"
fi
python3 - <<'PY'
import ast, json, pathlib, yaml
n = 0
for p in pathlib.Path('.').rglob('*'):
    if '.git' in p.parts or not p.is_file():
        continue
    if p.suffix == '.py' or p.name == 'owui-manifest':
        ast.parse(p.read_text(), str(p)); n += 1
    elif p.suffix == '.json':
        json.loads(p.read_text()); n += 1
    elif p.suffix in ('.yml', '.yaml'):
        yaml.safe_load(p.read_text()); n += 1
print(f'python/json/yaml parse: {n} files OK')
PY
# Every s6 dependency must name an existing service.
for dep in rootfs/etc/s6-overlay/s6-rc.d/*/dependencies.d/*; do
  d=$(basename "$dep"); [[ "$d" == base || -d "rootfs/etc/s6-overlay/s6-rc.d/$d" ]] || { echo "unknown dependency $dep"; exit 1; }
done
echo "s6 dependencies OK"
