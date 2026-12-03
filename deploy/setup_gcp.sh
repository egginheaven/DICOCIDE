#!/usr/bin/env bash
# GCP VM(Debian/Ubuntu)에서 봇을 24시간 실행하도록 한 번에 세팅하는 스크립트
# 사용법: 프로젝트 폴더에서  bash deploy/setup_gcp.sh
set -euo pipefail

BOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BOT_USER="$(whoami)"
SERVICE=dicocide

echo "==> 1. 패키지 설치"
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip git

echo "==> 2. 스왑 메모리 1GB 추가 (e2-micro 램 1GB 부족으로 봇이 죽는 것 방지)"
if ! sudo swapon --show | grep -q '/swapfile'; then
  sudo fallocate -l 1G /swapfile || sudo dd if=/dev/zero of=/swapfile bs=1M count=1024
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
else
  echo "   이미 스왑이 있습니다. 건너뜀"
fi

echo "==> 3. 파이썬 가상환경 + 라이브러리 설치"
cd "$BOT_DIR"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

echo "==> 4. 필수 파일 확인"
[ -f .env ] || echo "   ⚠️  .env 파일이 없습니다! 만든 뒤 'sudo systemctl restart $SERVICE' 하세요."
[ -f credentials.json ] || echo "   ⚠️  credentials.json 파일이 없습니다! 업로드 뒤 'sudo systemctl restart $SERVICE' 하세요."

echo "==> 5. systemd 서비스 등록 (자동 시작 + 꺼지면 자동 재시작)"
sed -e "s#__USER__#$BOT_USER#g" -e "s#__DIR__#$BOT_DIR#g" deploy/dicocide.service \
  | sudo tee /etc/systemd/system/$SERVICE.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable $SERVICE
sudo systemctl restart $SERVICE

echo
echo "✅ 완료! 상태 확인:  sudo systemctl status $SERVICE"
echo "   실시간 로그:       journalctl -u $SERVICE -f"
