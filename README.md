# HOMEFINDER

카메라로 주변의 대상을 탐지하고, 저장된 사진·장소·시각을 바탕으로 과거 기록을 검색하는 로컬 웹 서비스입니다. PC 카메라와 Raspberry Pi 카메라를 지원하며, 사진 설명과 검색 답변은 로컬 AI 모델로 생성합니다.

## 1. 주요 기능

| 화면 | 기능 |
| --- | --- |
| 대시보드 | 탐지 대상 기록 수, 관측 장소, 종류별 최근 탐지 최대 4개 |
| 기록 검색 | 80종 탐지 대상 검색, 최근 관측 정보, LLM 답변, 과거 기록 펼치기 |
| 촬영 기록 | 오늘·어제·전체·날짜별 조회, 30개씩 더 보기, 새 기록 알림 |
| 실시간 촬영 | 카메라 선택, 장소 지정, 탐지 사각형·종류·개수 표시, 기록 저장 |
| 기기 연결 | Pi 주소 설정, 카메라·마이크·OLED 통합 연결 및 해제 |

촬영 기록의 제목은 가장 높은 신뢰도로 탐지된 대상입니다. 상세 보기에서는 촬영 시각·장소·사진·탐지 종류별 개수와 신뢰도·VLM 설명을 확인합니다.

## 2. 실행 방법

이 README가 있는 폴더가 프로젝트 루트입니다. 저장소를 내려받은 뒤 아래 명령은 이 위치에서 실행합니다.

GitLab에는 실행 코드와 README 화면 예시를 포함합니다. AI 모델(`models/`), 가상환경(`.venv/`, `.python/`), 촬영 데이터(`data/`), 실행 로그(`outputs/`)는 포함하지 않습니다. **서버 실행 전에 아래 모델 파일을 별도로 준비해야 합니다.**

### PC 서버

Python 3.12 환경을 기준으로 개발했습니다. Windows에서 가상환경과 의존성을 준비합니다.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
./run.cmd
```

접속 주소: **http://127.0.0.1:8000**

다른 포트로 실행하려면 `run.cmd 8001` 또는 `./run.ps1 -Port 8001`을 사용합니다. `llama-cpp-python` 설치가 소스 빌드로 진행되는 환경에서는 CMake와 C++ 빌드 도구가 필요할 수 있습니다.

`run.cmd`와 `run.ps1`은 프로젝트 내부 `.venv`를 우선 사용합니다. 기존 개발 환경을 위한 상위·인접 폴더 탐색도 포함하지만, 새 환경에서는 위와 같이 루트에 `.venv`를 만들면 됩니다. 가상환경 자체는 배포 파일에 포함하지 않습니다.

### 모델 파일

프로젝트 루트에 `models/` 폴더를 만들고 아래 파일을 정확한 이름으로 배치합니다. 모델 파일은 저장소에 포함되지 않으며, 기존 실행 환경에서 복사하거나 해당 모델의 배포본을 별도로 준비합니다. 모델 경로는 소스에서 프로젝트 루트를 기준으로 계산합니다.

| 파일 | 용도 |
| --- | --- |
| `yolo11n.pt` | YOLO 객체 탐지 |
| `Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf` | 사진 설명 VLM |
| `mmproj-Qwen2.5-VL-3B-Instruct-f16.gguf` | VLM 이미지 인코딩용 프로젝터 |
| `Qwen3-4B-Q4_K_M.gguf` | 기록 기반 검색 답변 LLM |
| `gesture_recognizer.task` | 기존 기기 연동 API의 제스처 모델 |

모델 파일 총크기는 약 5.8GB입니다. VLM과 LLM은 최초 요청 시 로드되므로 첫 응답은 더 오래 걸릴 수 있습니다. 기본 추론 장치는 CPU이며, 외부 AI API 키는 사용하지 않습니다.

### Raspberry Pi 연동

PC 카메라만 사용할 때는 Pi 설정이 필요하지 않습니다.

Pi에는 Picamera2, gpiozero, luma.oled, Pillow와 USB 마이크의 ALSA 설정이 필요합니다. 음성 인식은 `whisper.cpp`의 `base` 모델을 사용하며 `raspberrypi/setup_whisper.sh`로 준비할 수 있습니다.

1. `raspberrypi/`의 Python 파일을 Pi의 `/home/pi/`에 배치합니다.
2. `/home/pi/venv`에 Pi용 실행 환경을 준비합니다. Picamera2는 Raspberry Pi OS 패키지를 사용하므로 필요하면 `--system-site-packages`로 가상환경을 생성합니다.
3. `camera-stream.service`를 설치하고 실행합니다.

```bash
sudo cp camera-stream.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now camera-stream.service
```

서비스 파일은 `pi` 사용자와 `/home/pi/venv/bin/python3` 경로를 기준으로 하므로 다른 환경에서는 수정합니다. 웹의 **기기 연결**에서 같은 네트워크의 Pi IPv4 주소를 저장한 뒤 **연결하기**를 누릅니다.

- 스트림·제어 서버: TCP 8080
- PTT 버튼: GPIO 23
- OLED: SSD1306 128×64, SPI0, DC GPIO 25, RST GPIO 22
- 연결하기: 카메라·마이크·OLED 켜기
- 연결해제: 촬영·마이크 입력 중단, OLED 화면 지우기 및 끄기
- 해제 후 OLED 표시 요청은 차단하며, 제어 서버는 재연결을 위해 계속 실행

Pi 서비스가 시작될 때 장치가 활성화되는 구조입니다. USB 마이크 장치는 `voice_input.py`의 ALSA 설정과 실제 장치를 맞춰야 합니다.

## 3. 시스템 구조

```text
PC 카메라 ─────────────────────┐
                              ▼
Pi 카메라 → MJPEG 중계 → 웹 브라우저 → FastAPI 서버
Pi PTT → Whisper → 음성 질문 ──┘          │
                                        ├─ YOLO11n → 탐지 결과
                                        ├─ SQLite → 촬영·관측 이력 / 검색
                                        ├─ Pillow → 사각형 포함 JPEG 저장
                                        ├─ Qwen2.5-VL → 저장 사진 설명
                                        └─ Qwen3 → 검색 기록 기반 답변
```

| 계층 | 기술 | 역할 |
| --- | --- | --- |
| 웹 | HTML, CSS, JavaScript | 메뉴 전환, 카메라 입력, SVG 사각형, 비동기 조회 |
| API | FastAPI, Uvicorn, httpx | 사진 수신, AI 추론 연결, Pi 통신 |
| 저장 | SQLite, JPEG | 기록·탐지 메타데이터·사진·설명 캐시 |
| 객체 탐지 | Ultralytics YOLO11n | COCO 80종, 신뢰도와 bounding box 생성 |
| 생성 모델 | llama-cpp-python | GGUF VLM·LLM 로컬 추론 |
| Pi | Picamera2, gpiozero, luma.oled, whisper.cpp | 영상·음성 입력과 OLED 출력 |

## 4. 상세 처리 방식

### 실시간 탐지와 기록 저장

브라우저는 카메라 프레임을 JPEG로 전송합니다. 화면 사각형, 촬영 기록 저장, 대상 추적은 별도의 요청 흐름으로 처리합니다.

| 흐름 | 주기·조건 | 결과 |
| --- | --- | --- |
| 실시간 미리보기 | 탐지 응답 후 약 0.5초 대기 | 전체 탐지 사각형과 종류별 개수 |
| 촬영 기록 | 약 1초 목표 간격, 이전 요청 완료 후 다음 실행 | 탐지 결과·촬영 시각·장소, 선택적 사진 |
| 대상 관측·추적 | 처리 완료 후 약 4초 대기 | 대상 후보별 마지막 관측과 장소 이력 |

요청을 중첩하지 않으므로 추론·통신 시간이 길면 실제 간격이 늘어납니다. 브라우저를 닫으면 자동 기록도 종료됩니다.

촬영 기록은 **유효한 탐지 결과가 1개 이상일 때만** 저장합니다. 클래스·신뢰도·좌표 형식을 검사하며, 탐지 실패·결과 누락·탐지 0개는 기록과 사진을 만들지 않습니다. 사진 저장을 꺼도 정상 탐지의 시각·장소·종류·신뢰도·좌표는 남습니다.

사진 저장 시 긴 변 최대 640px, JPEG 품질 55를 사용합니다. **저장할 프레임 자체를 탐지한 뒤** 사각형·라벨·신뢰도를 이미지에 그려 저장하므로 미리보기의 다른 시점 결과를 붙이지 않습니다. 대상 추적용 대표 사진은 별도 `photos/`에 저장되며 촬영 기록의 `snapshots/`와 구분됩니다.

### 대상 추적과 대시보드

대상의 종류·외형 특징·박스 겹침·세션 연속성을 비교해 같은 대상 후보를 연결합니다. 사람 식별이나 개체 재식별을 보장하는 기능은 아니며, 자세 변화나 가림에 따라 같은 대상이 여러 후보로 나뉠 수 있습니다.

대시보드의 개수는 **추적된 대상 후보 수**이며 사진 수나 종류 수와 다릅니다. 최근 탐지는 최근 후보 목록에서 종류별 가장 최신 기록 하나를 선택해 최대 4종류를 표시합니다.

### 기록 검색과 LLM 답변

검색어에서 한국어·영문 탐지 종류와 별칭을 찾습니다. 여러 종류가 매칭되면 후보를 선택하도록 안내합니다. 사람·동물·가구를 포함한 전체 80종을 조회하며, 탐지 지원 목록 밖의 임의 물건을 새로 학습하지는 않습니다.

대상 관측 이력과 촬영 기록의 탐지 메타데이터에서 최신 관측을 비교합니다. 장소·시각·개수·사진을 먼저 표시한 뒤, Qwen3-4B가 동일한 기록을 근거로 답변을 작성합니다. 생성 실패 시 저장 기록 안내를 유지합니다.

**과거 기록**은 촬영 기록과 대상 관측 이력을 함께 조회합니다. 시각과 고유 키를 기준으로 페이지를 나누므로 같은 시각의 기록도 이어 볼 수 있습니다. 두 흐름에서 기록한 가까운 시점의 관측이 각각 표시될 수 있습니다.

### VLM 장면 설명

상세 보기에서 **사진 설명하기**를 누르면 저장 사진을 읽어 Qwen2.5-VL-3B로 분석합니다. 카메라가 꺼져 있어도 실행할 수 있습니다.

- 입력 긴 변 최대 448px, 최대 출력 160토큰
- 백그라운드 작업 상태: 대기·완료·오류
- 사진 경로 해시로 결과를 캐시해 동일 사진의 중복 추론 방지
- 동시에 한 사진만 분석하며 상세 창을 닫아도 작업 계속
- 빈 응답·한국어 생성 실패·출력 중단·모델 오류를 구분

VLM 설명은 사진의 참고 설명입니다. 탐지 여부나 실제 현재 위치의 근거로 사용하지 않습니다.

### 날짜별 조회와 새 기록

촬영 기록은 한국 시간 기준으로 날짜를 선택하고 30개씩 추가 조회합니다. 최초 조회 시 최대 기록 ID를 고정해 새 기록이 추가되어도 읽던 페이지가 밀리지 않게 했습니다. 이후 추가분은 **새 기록 N개** 버튼으로 알리며, 누르면 최신 목록을 다시 조회합니다.

### 동시 처리와 종료

모델별 잠금으로 중복 초기화와 동시 추론 충돌을 막습니다. 브라우저의 세대 번호와 서버의 활성 세션 검사로 종료 후 늦게 도착한 응답·저장 요청을 차단합니다. OLED는 연결 상태와 별도로 잠금을 사용하며 해제 상태에서는 늦은 출력 요청을 무시합니다.

## 5. 데이터 및 API

| 데이터 | 역할 |
| --- | --- |
| `capture_records` | 촬영 시각·장소·사진 경로·탐지 배열·상태 |
| `items`, `item_observations`, `item_samples` | 대상 후보·장소 이력·외형 참조 |
| `sightings` | 종류별 관측 기록 |
| `camera_sessions` | 기록 세션 활성 상태 |
| `photo_descriptions` | 사진별 VLM 작업 상태와 결과 |
| `home_settings`, `home_favorites` | 기기 설정·즐겨찾기 |

주요 API는 다음과 같습니다. 전체 명세는 서버 실행 후 **http://127.0.0.1:8000/docs**에서 확인합니다.

| 메서드·경로 | 역할 |
| --- | --- |
| `POST /api/yolo-detect` | 실시간 탐지 |
| `POST /api/camera-sessions` | 기록 세션 시작 |
| `DELETE /api/camera-sessions/{id}` | 세션 종료 |
| `POST /api/camera-snapshots` | 같은 프레임 탐지 및 촬영 기록 저장 |
| `POST /api/observe` | 대상 관측·추적 |
| `GET /api/home/capture-records` | 날짜·커서 기반 촬영 기록 조회 |
| `GET /api/home/capture-records/{id}` | 사진·탐지 정보 상세 |
| `POST /api/search`, `POST /api/search-answer` | 기록 검색과 LLM 답변 |
| `GET /api/home/search-history` | 대상별 과거 기록 |
| `GET/POST /api/home/capture-records/{id}/photo-description` | VLM 상태 조회·분석 요청 |
| `POST /api/home/device/connect`, `/disconnect` | Pi 장치 통합 켜기·끄기 |

## 6. 폴더 구조

```text
.
├─ README.md
├─ requirements.txt
├─ run.cmd / run.ps1
├─ app/
│  ├─ main.py                 API·추론 연결·촬영 기록
│  ├─ models.py               YOLO / VLM / LLM 로딩·추론
│  ├─ identity.py             대상 추적·관측 이력
│  ├─ catalog.py              탐지 종류·한국어 이름·별칭
│  ├─ home.py                 대시보드·설정·Pi 연결
│  ├─ photo_descriptions.py   비동기 VLM·결과 캐시
│  ├─ perception.py           출력 정규화·검색 답변 해석
│  ├─ workflow.py             기존 멀티모달 작업 처리
│  ├─ device/                Pi 중계·기존 기기 API
│  └─ static/                웹 화면·스타일·탐지 오버레이
├─ models/                   별도 준비: Git 제외
├─ raspberrypi/              Pi 서버·PTT·OLED·서비스 설정
├─ docs/images/              README 화면 예시
├─ data/baseline/            실행 시 생성
│  ├─ sightings.db
│  ├─ photos/                대상 관측 대표 사진
│  └─ snapshots/             사각형 포함 촬영 사진
└─ outputs/baseline/         실행 시 생성되는 추론 로그
```

관측 데이터와 AI 모델은 서버를 실행한 PC에 보관됩니다. 기존 실습 호환용 기기·제스처 API가 일부 포함되어 있지만 현재 웹 메뉴는 위 5개 화면으로 구성됩니다.

## 7. 화면 예시

Pi 카메라로 촬영한 실제 탐지 기록과 로컬 AI의 검색 답변·장면 설명입니다. 아래 화면 예시는 `docs/images/`에 포함되며, 촬영 원본과 기록 DB는 저장소에 포함되지 않습니다. 처음 실행하면 빈 기록으로 시작하고 필요한 데이터 폴더와 DB가 자동 생성됩니다.

### 대시보드

탐지 종류별 최근 관측을 중복 없이 표시합니다.

![대시보드](docs/images/dashboard.jpg)

### 실시간 촬영

카메라 영상에 탐지 사각형·종류·신뢰도를 표시합니다.

![실시간 물건 탐지](docs/images/capture.jpg)

### 촬영 기록

탐지된 사진을 날짜별로 조회하고, 가장 높은 신뢰도의 탐지 대상을 제목으로 표시합니다.

![날짜별 촬영 기록](docs/images/records.jpg)

### 기록 검색

노트북 검색 결과의 사진·장소·관측 시각과 LLM 답변입니다. 과거 기록은 펼쳐서 확인합니다.

![노트북 검색 결과와 AI 답변](docs/images/search.jpg)

### 상세 보기

저장된 사진에서 탐지 사각형과 촬영 정보를 확인합니다.

![탐지 사진 상세 보기](docs/images/detail.jpg)

탐지 종류별 개수·신뢰도와 저장 사진을 분석한 VLM 장면 설명을 표시합니다.

![탐지 정보와 VLM 장면 설명](docs/images/description.jpg)

### 기기 연결

연결해제 후 카메라·마이크·디스플레이가 꺼진 상태입니다.

![기기 연결해제 상태](docs/images/devices.jpg)