#!/usr/bin/env bash
# Fail if tracked or to-be-tracked files contain credentials.
set -euo pipefail
cd "$(dirname "$0")/.."
files=$(git ls-files --cached --others --exclude-standard)
if grep -qxE '(.*/)?\.env' <<< "$files"; then echo ".env would be committed"; exit 1; fi
pattern='gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|hf_[A-Za-z0-9]{30,}|rpa_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
if grep -nIE -e "$pattern" $files; then echo "possible secret found"; exit 1; fi
echo "no secrets found in $(wc -l <<< "$files") files"
