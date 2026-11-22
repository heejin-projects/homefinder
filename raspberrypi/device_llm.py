"""D5 온디바이스 도구 선택. 모델은 첫 요청에 한 번 로드하며 대화는 저장하지 않는다."""
import json
import logging
import os
import re
import time
from pathlib import Path
from threading import Lock

try:
    from .tool_contract import SYSTEM_PROMPT
except ImportError:
    from tool_contract import SYSTEM_PROMPT

MODEL_PATH = Path(os.environ.get("DEVICE_LLM_MODEL", str(Path.home() / "models/Qwen3-1.7B-Q4_K_M.gguf")))
TOOL_SCHEMA = {
    "type": "object",
    "properties": {
        "tool": {"type": "string", "enum": ["move", "describe", "ask"]},
        "args": {
            "type": "object",
            "properties": {
                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "steps": {"type": "integer", "minimum": 1, "maximum": 10},
            },
            "additionalProperties": False,
        },
        "message": {"type": "string"},
    },
    "required": ["tool", "args", "message"],
    "additionalProperties": False,
}
_model = None
_lock = Lock()


def infer(user_content, history):
    global _model
    turns = []
    for turn in history if isinstance(history, list) else []:
        if isinstance(turn, dict) and turn.get("role") in ("user", "assistant") and isinstance(turn.get("content"), str):
            turns.append({"role": turn["role"], "content": turn["content"]})
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *turns,
                {"role": "user", "content": user_content + " /no_think"}]
    started = time.monotonic()
    with _lock:
        if _model is None:
            from llama_cpp import Llama
            _model = Llama(model_path=str(MODEL_PATH), n_ctx=4096,
                           n_threads=4, n_batch=128, verbose=False)
            logging.info("D5: Qwen3-1.7B 모델 로드 완료")
        response = _model.create_chat_completion(
            messages=messages, max_tokens=200, temperature=0.0,
            response_format={"type": "json_object", "schema": TOOL_SCHEMA})
    raw = response["choices"][0]["message"]["content"] or ""
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("tool") not in ("move", "describe", "ask"):
        raise ValueError("invalid model response")
    logging.info("D5: %.2fs tool=%s", time.monotonic() - started, data["tool"])
    return data
