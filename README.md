# 구글 스프레드시트 연동 디스코드 봇

discord.py를 기반으로 작동하며 구글 스프레드시트를 데이터베이스(DB)로 활용하는 다목적 디스코드 봇입니다. 구글 클라우드 플랫폼 환경에서 24시간 상시 호스팅되도록 설계되었습니다.

## 주요 기능

*   **스프레드시트 DB 연동**: gspread 라이브러리를 이용하여 구글 시트의 데이터를 읽고 씁니다.
*   **보급품 추첨 (/보급)**: 시트에 등록된 아이템 목록과 가중치(확률)를 기반으로 무작위 아이템을 추첨하여 임베드로 출력합니다.
*   **텍스트/밈 출력 및 저장**:
    *   `/스토리`: 지정된 카테고리에서 무작위 대사나 스크립트를 출력합니다.
    *   `/디어밈`: 시트에 저장된 단어 및 밈을 무작위로 출력합니다.
    *   `/단어습득하는신살자`: 디스코드 모달 창을 통해 새로운 텍스트를 입력받아 실시간으로 DB 시트에 추가합니다.
*   **경마 미니게임 (/경마)**: 시트에 등록된 캐릭터와 커스텀 이모지 데이터를 불러와 디스코드 채팅창 내에서 텍스트 기반 레이싱 게임을 진행합니다.
*   **TRPG 주사위 굴림 (/주사위)**: 일반적인 다면체 주사위(NdM) 및 더블크로스 3rd의 폭발형 주사위(NdxM) 굴림과 사칙연산을 지원합니다.
*   **자동 일정 알림 (스케줄러)**: 매일 지정된 시간(한국 시간 기준)에 시트에 등록된 일정을 확인하고, 당일 일정 발생 시 지정된 디스코드 채널에 알림을 전송합니다.
*   **데이터 동기화 (/동기화)**: 봇을 재시작하지 않고도 명령어 하나로 구글 시트의 변경된 데이터를 봇의 메모리로 갱신합니다.
*   **마피아 게임 (/마피아)**: 버튼으로 참가자를 모집해 마피아 게임을 진행합니다. 직업은 마피아·경찰·의사·시민이며, 7명 이상이면 마피아가 2명이 됩니다. 직업 확인·밤 행동·투표는 모두 '나에게만 보이는' 메시지로 처리됩니다. (`/마피아종료`로 강제 종료)
*   **금칙어 게임 (/금칙어)**: 참가자끼리 서로의 금칙어(2글자 이상)를 정해주고, 자기 금칙어를 채팅으로 말하면 탈락합니다. 마지막 1명이 우승. (`/금칙어종료`로 강제 종료)

## 프로젝트 구조

```text
├── cogs/
│   ├── dice.py            # 주사위 굴림 명령어
│   ├── forbidden.py       # 금칙어 게임
│   ├── horse.py           # 경마 미니게임 명령어
│   ├── mafia.py           # 마피아 게임
│   ├── ohaasa.py          # 오하아사 크롤링 명령어
│   ├── schedule.py        # 일정 자동 알림 및 동기화 명령어
│   ├── script.py          # 스토리 및 밈 출력/저장 명령어
│   └── supply.py          # 보급품 추첨 명령어
├── deploy/
│   ├── setup.sh           # GCP 서버 최초 설치 + 24시간 자동 실행(systemd) 등록
│   └── update.sh          # 최신 코드 받아서 재시작
├── .env                   # 환경변수 (토큰, 시트 ID, 채널 ID 등) - 깃허브에 올리지 않음
├── credentials.json       # 구글 API 서비스 계정 인증 키 - 깃허브에 올리지 않음
├── database.py            # 구글 스프레드시트 연동 모듈
├── game_utils.py          # 미니게임 공용 참가자 모집 기능
├── requirements.txt       # 필요한 파이썬 라이브러리 목록
└── main.py                # 봇 기본 설정 및 실행 파일
```

## 설치 및 실행 방법

### 1. 요구 사항
*   Python 3.8 이상
*   디스코드 개발자 포털에서 발급받은 봇 토큰 (Bot, application.commands 권한 필요)
*   구글 클라우드 콘솔에서 생성한 서비스 계정 키 (credentials.json)
*   데이터베이스로 사용할 구글 스프레드시트 (해당 시트에 서비스 계정 이메일을 편집자로 초대해야 함)

### 2. 패키지 설치
가상환경을 생성하고 접속한 뒤, 필요한 파이썬 라이브러리를 설치합니다.
```bash
python -m venv .venv
source .venv/bin/activate  # Windows의 경우: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. 환경 변수 설정
프로젝트 최상단 디렉토리에 `.env` 파일을 생성하고 아래의 정보를 입력합니다.
```env
DISCORD_TOKEN=당신의_디스코드_봇_토큰
SPREADSHEET_ID=당신의_구글_스프레드시트_ID
ANNOUNCE_CHANNEL_ID=일정_알림을_보낼_디스코드_채널_ID
# (선택) 서버 ID를 넣으면 새 슬래시 명령어가 그 서버에 즉시 반영됩니다. (안 넣으면 최대 1시간)
GUILD_ID=디스코드_서버_ID
```

### 3-1. 디스코드 개발자 포털 설정 (금칙어 게임용)
[Discord Developer Portal](https://discord.com/developers/applications) → 내 봇 → **Bot** 탭 → **Privileged Gateway Intents**에서 **MESSAGE CONTENT INTENT**를 켜고 저장합니다.
금칙어 게임이 채팅 내용을 읽어야 하기 때문입니다. (꺼져 있으면 봇은 금칙어 게임만 빼고 정상 실행됩니다)

### 4. 봇 실행
```bash
python main.py
```

## 데이터베이스 시트 구성 (참고사항)

봇이 정상적으로 작동하려면 연결된 스프레드시트에 반드시 아래의 탭(시트 이름)이 존재해야 합니다.
*   **보급**: [아이템명, 빈도, 설명, 이미지 링크] 열로 구성 (1행 헤더)
*   **스크립트**: 각 열의 1행을 카테고리명으로 사용하며, 그 아래로 데이터 입력
*   **디어밈**: A열에 데이터만 입력 (헤더 없음)
*   **경마**: [이름, 이모지_id] 열로 구성 (1행 헤더)
*   **일정**: [이름, 날짜, 매년 반복 여부, 설명] 열로 구성 (1행 헤더)

---

## GCP 무료 서버(e2-micro)에서 24시간 운영하기

### 왜 봇이 혼자 꺼졌을까?
*   **SSH 창에서 `python main.py`로 실행한 경우**: SSH 창을 닫거나 연결이 끊기면 봇도 같이 꺼집니다. (가장 흔한 원인)
*   **메모리 부족**: 무료 e2-micro는 RAM이 1GB라서, 메모리가 모자라면 리눅스가 프로세스를 강제 종료합니다.
*   **오류로 종료 / VM 재부팅**: 한 번 죽으면 아무도 다시 켜주지 않았습니다.

→ 이제는 `deploy/setup.sh`가 **systemd 서비스**로 등록해서, SSH를 닫아도 계속 돌고, 어떤 이유로 꺼지든 10초 뒤 자동 재시작되며, VM이 재부팅돼도 자동으로 켜집니다. 스왑 메모리 2GB도 추가해 메모리 부족도 막습니다.
코드 쪽에서도 구글 시트 호출이 봇을 멈추게 하던 문제, 일정 알림 루프가 오류 한 번에 영구 정지하던 문제를 고쳤습니다.

### 1단계: VM 만들기 (무료 조건 꼭 지키기)
1.  [Google Cloud 콘솔](https://console.cloud.google.com/)에 접속해 프로젝트를 만들고 결제 계정을 연결합니다. (무료 등급도 카드 등록이 필요합니다)
2.  왼쪽 메뉴 → **Compute Engine** → **VM 인스턴스** → (처음이면 API 사용 설정) → **인스턴스 만들기**
3.  아래처럼 설정합니다. **하나라도 다르면 요금이 나올 수 있습니다.**

| 항목 | 값 |
|---|---|
| 리전 | `us-west1`(오리건), `us-central1`(아이오와), `us-east1`(사우스캐롤라이나) 중 하나 |
| 머신 유형 | 시리즈 **E2** → **e2-micro** |
| 부팅 디스크 | 운영체제 **Debian 12**, 디스크 유형 **표준 영구 디스크(Standard persistent disk)**, 크기 **30GB 이하** |
| 방화벽 | HTTP/HTTPS 허용 체크 불필요 (봇은 들어오는 연결이 필요 없음) |

> 💡 디스크 유형 기본값이 '균형 있는 영구 디스크(Balanced)'로 되어 있는데, 이건 무료가 아니니 꼭 **표준**으로 바꾸세요.
> 💡 **결제 → 예산 및 알림**에서 예산(예: 1,000원)을 만들어두면 혹시 요금이 생길 때 메일로 알려줍니다.

4.  **만들기**를 누르고, 생성되면 목록에서 **SSH** 버튼을 눌러 브라우저 터미널을 엽니다.

### 2단계: 코드 받기
SSH 창에서 한 줄씩 실행합니다.
```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/egginheaven/DICOCIDE.git
cd DICOCIDE
```
> 저장소가 비공개라면 `git clone` 시 깃허브 아이디와 **Personal Access Token**(비밀번호 대신)을 입력해야 합니다.
> (GitHub → Settings → Developer settings → Personal access tokens에서 발급)

### 3단계: 비밀 파일 업로드 (.env, credentials.json)
이 두 파일은 깃허브에 없으니 직접 올려야 합니다.
1.  SSH 창 오른쪽 위 **파일 업로드(UPLOAD FILE)** 버튼으로 `credentials.json`과 `.env`를 올립니다. (홈 폴더 `~`에 올라갑니다)
    *   윈도우에서 `.env`가 안 보이면 이름을 `env.txt`로 바꿔서 올린 뒤 아래 명령에서 이름을 맞춰주세요.
2.  프로젝트 폴더로 옮깁니다.
```bash
mv ~/credentials.json ~/.env ~/DICOCIDE/
```
3.  잘 들어갔는지 확인합니다.
```bash
ls -a ~/DICOCIDE
```

### 4단계: 설치 + 24시간 자동 실행 등록
```bash
cd ~/DICOCIDE && bash deploy/setup.sh
```
끝나면 봇이 바로 켜집니다. 이제 SSH 창을 닫아도 됩니다.

### 자주 쓰는 명령어
| 하고 싶은 것 | 명령어 |
|---|---|
| 봇 상태 확인 | `sudo systemctl status dicocide` |
| 실시간 로그 보기 (Ctrl+C로 나가기) | `journalctl -u dicocide -f` |
| 최근 로그 200줄 | `journalctl -u dicocide -n 200` |
| 봇 재시작 | `sudo systemctl restart dicocide` |
| 봇 끄기 / 켜기 | `sudo systemctl stop dicocide` / `sudo systemctl start dicocide` |
| 깃허브 최신 코드로 업데이트 | `cd ~/DICOCIDE && bash deploy/update.sh` |
| `.env` 수정 | `nano ~/DICOCIDE/.env` 후 `sudo systemctl restart dicocide` |

> ⚠️ systemd로 돌고 있을 때 SSH에서 `python main.py`를 또 실행하면 봇이 2개 떠서 명령어가 두 번 응답합니다. 테스트하려면 먼저 `sudo systemctl stop dicocide` 하세요.

