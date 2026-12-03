#!/usr/bin/env bash
# 깃허브의 최신 코드를 받아서 봇을 재시작합니다.
# 사용법: 프로젝트 폴더에서  bash deploy/update.sh
set -euo pipefail
BOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$BOT_DIR"
git pull
"$BOT_DIR/.venv/bin/pip" install -r requirements.txt
sudo systemctl restart dicocide
echo "✅ 업데이트 완료. 로그: journalctl -u dicocide -f"
