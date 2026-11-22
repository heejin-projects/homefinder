"""Day2 PTT/STT. 카메라와 독립적이며 import 시 하드웨어를 열지 않는다."""
import logging, os, re, subprocess, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock, Thread

VOICE_TEXT_PATH = "/voice-text"

# PTT 버튼은 GPIO 23(물리 16번 핀)이다.
# 내부 풀업(pull_up=True)을 쓰므로 버튼 반대쪽은 GND에 연결한다(누르면 LOW).
VOICE_BUTTON_PIN = 23
# gpiozero Button은 Pi 5 에서 이벤트 등록(lgpio gpio_claim_alert)이 'bad event request'로
# 실패한다. 그래서 InputDevice로 핀을 주기적으로 읽는다. 연속 샘플이 같아야 상태를
# 바꾸므로 채터링도 함께 걸러진다(20ms x 2 = 40ms).
VOICE_BUTTON_POLL_SECONDS = 0.02
VOICE_BUTTON_STABLE_SAMPLES = 2

# arecord로 녹음할 때 쓰는 ALSA 장치. 카드 번호는 사운드 장치 구성에 따라 바뀌므로
# `arecord -l`에 나오는 카드 이름으로 지정한다.
VOICE_ALSA_DEVICE = os.environ.get("VOICE_ALSA_DEVICE", "plughw:0,0")
# whisper.cpp가 16kHz mono를 기대하므로 이 포맷은 고정이다.
VOICE_SAMPLE_RATE = 16000
# [F205] 이보다 짧게 누른 버튼은 실수로 본다 — whisper를 돌리지 않고 seq도 올리지 않는다.
# 글자 수로 거르지 않는 이유: 되묻기에 답하는 '응'(한 글자)도 정상 발화다(F302).
VOICE_MIN_SECONDS = 0.5

# whisper.cpp는 파이썬 바인딩 대신 빌드된 바이너리를 subprocess로 호출한다.
# 아래 경로/이름은 whisper.cpp 버전에 따라 달라져 왔으므로(main → whisper-cli, make →
# cmake) 실물에서 실제 빌드 결과를 확인해 맞춘다.
WHISPER_DIR = Path.home() / "whisper.cpp"
WHISPER_BIN_PATH = WHISPER_DIR / "build" / "bin" / "whisper-cli"
WHISPER_MODEL_DIR = WHISPER_DIR / "models"
# Pi 5 실측(3초 오디오 기준): small = 10.3초, base = 2.7초로 약 3.8배 차이.
# 음성 프롬프트 뒤에 YOLO/VLM/LLM이 더 붙는 구조라 STT에서만 10초를 쓸 수 없어 base를
# 기본값으로 둔다. 인식 정확도가 부족하면 "small"로 바꾼다.
WHISPER_MODEL_SIZE = "base"
WHISPER_LANGUAGE = "ko"
# 인식이 이 시간을 넘기면 포기한다. 무한정 기다리면 STT 스레드가 영영 남는다.
WHISPER_TIMEOUT_SECONDS = 120
# 녹음 종료(terminate) 후 arecord가 파일을 닫을 때까지 기다리는 시간.
VOICE_RECORD_STOP_TIMEOUT_SECONDS = 5

# 가장 최근 음성 인식 결과. 대시보드가 1초 간격으로 /voice-text를 폴링하면서 seq가
# 커졌는지로 "새 발화인지"를 판별하므로, 값을 pop 하지 않고 계속 최신값을 그대로
# 돌려준다. seq는 STT가 끝나 text가 준비된 시점에 text와 함께 한 번에 올린다 — 먼저
# 올리면 대시보드가 아직 비어 있는 text를 새 결과로 보게 된다.
_voice_state = {"seq": 0, "text": ""}
# 녹음 중인 arecord 프로세스와 그 출력 파일, 녹음 시작 시각. 버튼 콜백 스레드와 요청
# 스레드가 모두 접근하므로 _voice_lock으로 보호한다.
_recording = {"process": None, "path": None, "started": 0.0}
_voice_lock = Lock()
_voice_stop = Event()
_voice_stop.set()
_voice_enabled = False
_voice_generation = 0
_voice_thread = None
_voice_button = None


def _watch_voice_button(button):
    """PTT 핀을 주기적으로 읽어 눌림 · 뗌이 확정되면 녹음을 시작 · 종료한다."""
    pressed = False
    changed_samples = 0
    while not _voice_stop.wait(VOICE_BUTTON_POLL_SECONDS):
        changed_samples = changed_samples + 1 if button.is_active != pressed else 0
        if changed_samples >= VOICE_BUTTON_STABLE_SAMPLES:
            pressed = not pressed
            changed_samples = 0
            if pressed:
                _start_recording()
            else:
                _stop_recording()


def _start_recording():
    """PTT 버튼을 누른 순간 arecord로 녹음을 시작한다(버튼 감시 스레드에서 호출)."""
    with _voice_lock:
        if not _voice_enabled or _voice_stop.is_set():
            return
        if _recording["process"] is not None:
            # 연타로 시작이 중복 호출된 경우. 이미 도는 녹음을 그대로 둔다.
            logging.info("PTT: 이미 녹음 중이므로 무시")
            return
        fd, path = tempfile.mkstemp(prefix="ptt_", suffix=".wav")
        os.close(fd)
        command = [
            "arecord",
            "-D", VOICE_ALSA_DEVICE,
            "-f", "S16_LE",
            "-r", str(VOICE_SAMPLE_RATE),
            "-c", "1",
            path,
        ]
        try:
            process = subprocess.Popen(
                command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        except (OSError, ValueError):
            # arecord가 없거나(alsa-utils 미설치) 실행할 수 없는 경우. 마이크가 없어도
            # 카메라/GPIO는 계속 동작해야 하므로 서버를 죽이지 않고 로그만 남긴다.
            logging.exception("PTT: arecord 실행 실패 (alsa-utils 설치 · I2S 마이크 설정 확인)")
            _safe_unlink(path)
            return
        _recording["process"] = process
        _recording["path"] = path
        _recording["started"] = time.monotonic()
    logging.info("PTT: 녹음 시작 -> %s", path)


def _stop_recording():
    """PTT 버튼을 뗀 순간 녹음을 끝내고, STT는 별도 스레드로 넘긴다."""
    with _voice_lock:
        process = _recording["process"]
        path = _recording["path"]
        duration = time.monotonic() - _recording["started"]
        generation = _voice_generation
        _recording["process"] = None
        _recording["path"] = None
    if process is None:
        return

    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=VOICE_RECORD_STOP_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        logging.warning("PTT: arecord가 종료되지 않아 강제 종료한다")
        process.kill()
        process.wait()

    if duration < VOICE_MIN_SECONDS:                  # [F205] 너무 짧은 발화는 보내지 않는다
        logging.info("PTT: %.2f초 — 너무 짧아 무시", duration)
        _safe_unlink(path)
        return
    logging.info("PTT: 녹음 종료 (%.1f초) -> %s", duration, path)

    # whisper.cpp 실행은 수 초 이상 걸리므로 콜백 스레드를 잡아두지 않고 넘긴다.
    _transcribing.set()
    _stt_executor.submit(_transcribe_worker, path, generation)


def _transcribe_worker(wav_path, generation):
    """녹음 파일을 whisper.cpp로 인식해 _voice_state에 반영하고 파일을 정리한다."""
    try:
        with _voice_lock:
            if not _voice_enabled or generation != _voice_generation:
                return
        text = _run_whisper(wav_path)
    except Exception:
        # STT가 실패해도 서버는 계속 살아 있어야 한다. 결과는 빈 문자열로 두고, 대시보드는
        # "빈 인식 결과는 프롬프트창을 채우지 않는다"는 규칙으로 이를 무시한다.
        logging.exception("STT: whisper 실행 중 예외")
        text = ""
    finally:
        _safe_unlink(wav_path)

    with _voice_lock:
        if not _voice_enabled or generation != _voice_generation:
            _transcribing.clear()
            return
        _voice_state["seq"] += 1
        _voice_state["text"] = text
        seq = _voice_state["seq"]
    _transcribing.clear()
    logging.info("STT: 결과 seq=%d text=%r", seq, text)


def _run_whisper(wav_path):
    """whisper.cpp 바이너리를 실행해 인식된 텍스트를 돌려준다(실패 시 빈 문자열)."""
    model_path = WHISPER_MODEL_DIR / f"ggml-{WHISPER_MODEL_SIZE}.bin"
    if not WHISPER_BIN_PATH.exists() or not model_path.exists():
        logging.error(
            "STT: whisper 바이너리/모델을 찾을 수 없다 (bin=%s, model=%s). whisper.cpp 빌드와 ggml-base.bin 다운로드 확인",
            WHISPER_BIN_PATH, model_path,
        )
        return ""

    command = [
        str(WHISPER_BIN_PATH),
        "-m", str(model_path),
        "-l", WHISPER_LANGUAGE,
        "--prompt", WHISPER_PROMPT,
        "-nt",                       # 타임스탬프 없이 인식 텍스트만 출력
        "-f", wav_path,
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", timeout=WHISPER_TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired:
        logging.error("STT: whisper 실행이 %d초를 넘겨 중단", WHISPER_TIMEOUT_SECONDS)
        return ""
    if result.returncode != 0:
        logging.error("STT: whisper 실패 (returncode=%d) %s", result.returncode, result.stderr.strip())
        return ""
    return correct_text(_clean_whisper_output(result.stdout))


def _clean_whisper_output(raw_text):
    """whisper 출력에서 실제 발화 텍스트만 남긴다.

    whisper.cpp는 무음 구간에 [BLANK_AUDIO], (음악) 같은 비발화 태그를 출력한다. 이런
    줄만 있는 결과는 사용자가 아무 말도 하지 않은 것이므로 빈 문자열로 접어, 대시보드가
    "빈 인식 결과"로 보고 그냥 무시하게 한다.
    """
    lines = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            continue
        if stripped.startswith("(") and stripped.endswith(")"):
            continue
        lines.append(stripped)
    return " ".join(re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", " ".join(lines)).split())


def _safe_unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass



_transcribing = Event()
_stt_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt")
WHISPER_PROMPT = "오른쪽, 왼쪽, 위, 아래, 한 칸, 두 칸, 세 칸, 네 칸, 다섯 칸, 여섯 칸, 일곱 칸, 여덟 칸, 아홉 칸, 열 칸, 이동해, 응, 앞에 뭐가 있어?"
VOICE_CORRECTIONS = {"오는 쪽": "오른쪽", "오른 쪽": "오른쪽", "오른족": "오른쪽", "왼 쪽": "왼쪽", "웬쪽": "왼쪽", "왼족": "왼쪽", "아레": "아래"}

def correct_text(text):
    for wrong, right in VOICE_CORRECTIONS.items():
        text = text.replace(wrong, right)
    return re.sub(r"(\d+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s*간(?![가-힣])", r"\1 칸", text)

def snapshot():
    with _voice_lock:
        return dict(_voice_state)

def enabled():
    with _voice_lock:
        return _voice_enabled


def start():
    global _voice_thread, _voice_button, _voice_enabled, _voice_generation
    from gpiozero import InputDevice
    if _voice_enabled:
        return _voice_button
    if _voice_thread is not None and _voice_thread.is_alive():
        raise RuntimeError("Previous PTT watcher is still stopping")
    button = InputDevice(VOICE_BUTTON_PIN, pull_up=True)
    with _voice_lock:
        _voice_generation += 1
        _voice_enabled = True
        _voice_state["text"] = ""
        _voice_stop.clear()
    _voice_button = button
    _voice_thread = Thread(target=_watch_voice_button, args=(button,), daemon=True)
    _voice_thread.start()
    logging.info("PTT: microphone input enabled, GPIO %s", VOICE_BUTTON_PIN)
    return button


def stop(button=None):
    global _voice_enabled, _voice_generation, _voice_button
    _voice_stop.set()
    with _voice_lock:
        _voice_enabled = False
        _voice_generation += 1
        _voice_state["text"] = ""
        process, path = _recording["process"], _recording["path"]
        _recording["process"] = None
        _recording["path"] = None
    if process is not None:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    if path:
        _safe_unlink(path)
    if _voice_thread is not None:
        _voice_thread.join(timeout=6)
    active_button = _voice_button or button
    if active_button is not None:
        active_button.close()
    _voice_button = None
    _transcribing.clear()
    logging.info("PTT: microphone input disabled; recording stopped")
