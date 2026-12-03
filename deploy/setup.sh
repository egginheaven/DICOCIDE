#!/usr/bin/env bash
# GCP(Debian/Ubuntu) VM에서 봇을 24시간 자동 실행되게 설치하는 스크립트.
# 사용법: 프로젝트 폴더에서  bash deploy/setup.sh
set -euo pipefail

BOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BOT_USER="$(whoami)"
SERVICE=dicocide

echo "==> 봇 폴더: $BOT_DIR / 실행 계정: $BOT_USER"

for f in .env credentials.json; do
  if [ ! -f "$BOT_DIR/$f" ]; then
    echo "[오류] $BOT_DIR/$f 파일이 없습니다. 먼저 업로드해주세요."; exit 1
  fi
done

echo "==> 패키지 설치"
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip git

# e2-micro는 메모리가 1GB뿐이라 메모리 부족(OOM)으로 프로세스가 죽을 수 있음 → 스왑 2GB 추가
if ! sudo swapon --show | grep -q /swapfile; then
  echo "==> 스왑 메모리 2GB 생성"
  sudo fallocate -l 2G /swapfile || sudo dd if=/dev/zero of=/swapfile bs=1M count=2048
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
fi

echo "==> 파이썬 가상환경 / 라이브러리 설치"
python3 -m venv "$BOT_DIR/.venv"
"$BOT_DIR/.venv/bin/pip" install --upgrade pip
"$BOT_DIR/.venv/bin/pip" install -r "$BOT_DIR/requirements.txt"

echo "==> systemd 서비스 등록 (/etc/systemd/system/$SERVICE.service)"
sudo tee /etc/systemd/system/$SERVICE.service > /dev/null <<UNIT
[Unit]
Description=DICOCIDE Discord Bot
After=network-online.target
Wants=network-online.target
# 재시작 횟수 제한 없음 (계속 실패해도 포기하지 않음)
StartLimitIntervalSec=0

[Service]
Type=simple
User=$BOT_USER
WorkingDirectory=$BOT_DIR
ExecStart=$BOT_DIR/.venv/bin/python -u $BOT_DIR/main.py
# 어떤 이유로 꺼지든 10초 뒤 자동 재시작
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable $SERVICE      # VM 재부팅 시 자동 시작
sudo systemctl restart $SERVICE

echo
echo "✅ 설치 완료! 상태 확인:  sudo systemctl status $SERVICE"
echo "   실시간 로그 보기:      journalctl -u $SERVICE -f"
