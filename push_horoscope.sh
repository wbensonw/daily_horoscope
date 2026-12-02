#!/usr/bin/env bash
set -eu

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
if [ "$(basename "$SCRIPT_DIR")" = "jetson" ]; then
  ROOT=$(dirname "$SCRIPT_DIR")
else
  ROOT=$SCRIPT_DIR
fi
cd "$ROOT"

if [ -n "${PYTHON:-}" ]; then
  PY=$PYTHON
elif command -v python3.13 >/dev/null 2>&1; then
  PY=python3.13
elif command -v python3 >/dev/null 2>&1; then
  PY=python3
else
  PY=python
fi

DAILY=data/daily_horoscope.json
SCHEMA=data/schema/daily_horoscope.schema.json

if [ ! -f "$DAILY" ] || [ ! -f "$SCHEMA" ]; then
  echo "找不到 $DAILY 或 $SCHEMA" >&2
  exit 1
fi

DATE=$("$PY" - "$DAILY" "$SCHEMA" <<'PY'
import json
import sys
from pathlib import Path

import jsonschema

daily_path, schema_path = sys.argv[1:]
document = json.loads(Path(daily_path).read_text(encoding="utf-8"))
schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
jsonschema.validate(document, schema)
print(document["date"])
PY
)

HISTORY="data/history/${DATE}.json"
SAMPLE=assets/sample/daily_horoscope.json
if [ ! -f "$HISTORY" ] || [ ! -f "$SAMPLE" ]; then
  echo "找不到 $HISTORY 或 $SAMPLE。請先成功執行 generate_astrology.py。" >&2
  exit 1
fi

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "這個目錄還不是 git 倉庫。請把 /home/wbensonw/WORK/daily_horoscope 接上你的公開 GitHub 倉庫。" >&2
  exit 1
fi

if ! git remote get-url origin >/dev/null 2>&1; then
  echo "尚未設定 origin。請你自己加入公開倉庫，這個腳本不會修改 git config。例如：" >&2
  echo "git remote add origin git@github.com:OWNER/REPO.git" >&2
  exit 1
fi

if ! git config user.name >/dev/null || ! git config user.email >/dev/null; then
  echo "git 尚未設定 user.name 或 user.email。請你自己設定一次，這個腳本不會修改 git config。" >&2
  exit 1
fi

git add -- "$DAILY" "$HISTORY" "$SAMPLE"
if git diff --cached --quiet; then
  echo "沒有新的運勢變更，不提交。"
  exit 0
fi

git commit -m "Publish horoscope for ${DATE}."
git push origin HEAD
echo "已推送 ${DATE} 的運勢。"
