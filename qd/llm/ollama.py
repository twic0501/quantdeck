"""Client Ollama — chỉ dùng để DIỄN GIẢI, không dùng để chấm điểm.

Ba bẫy đã biết khi dùng model local sinh JSON (rút từ dự án trước, không phải
suy đoán):

1. `think: true` làm model cạn token rồi trả content rỗng với
   `done_reason="length"`. Luôn tắt.
2. Model hay bọc JSON trong ```json ... ``` dù đã yêu cầu JSON thuần.
3. Field bắt buộc trong schema KHÔNG được có giá trị mặc định: model trả sai
   tên khoá vẫn validate thành công với giá trị rỗng, và ta im lặng nhận rác.
"""

from __future__ import annotations

import json
import re
from typing import Any

import requests

from qd.core.config import get_config


class LLMUnavailable(RuntimeError):
    pass


def _strip_fence(s: str) -> str:
    s = s.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    if m:
        return m.group(1).strip()
    return s


def available() -> bool:
    cfg = get_config().llm
    if not cfg.enabled:
        return False
    try:
        r = requests.get(f"{cfg.host}/api/tags", timeout=4)
        return r.status_code == 200
    except requests.RequestException:
        return False


def models() -> list[str]:
    cfg = get_config().llm
    try:
        r = requests.get(f"{cfg.host}/api/tags", timeout=5)
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", [])]
    except requests.RequestException:
        return []


def embed(texts: list[str], model: str = "nomic-embed-text") -> list[list[float]]:
    """Local embeddings used for deduplication; never participates in scoring."""
    cfg = get_config().llm
    try:
        r = requests.post(f"{cfg.host}/api/embed",
                          json={"model": model, "input": texts}, timeout=min(cfg.timeout, 30))
        r.raise_for_status()
        return [[float(x) for x in row] for row in r.json().get("embeddings", [])]
    except (requests.RequestException, TypeError, ValueError) as exc:
        raise LLMUnavailable(f"Khong tao duoc embedding local: {exc}") from exc


def chat(prompt: str, system: str = "", model: str | None = None,
         num_predict: int = 1200) -> str:
    cfg = get_config().llm
    body = {
        "model": model or cfg.model,
        "messages": ([{"role": "system", "content": system}] if system else [])
                    + [{"role": "user", "content": prompt}],
        "stream": False,
        "think": cfg.think,
        "options": {"num_ctx": cfg.num_ctx, "num_predict": num_predict,
                    "temperature": 0.3},
    }
    try:
        r = requests.post(f"{cfg.host}/api/chat", json=body, timeout=cfg.timeout)
        r.raise_for_status()
    except requests.RequestException as e:
        raise LLMUnavailable(f"Khong goi duoc Ollama: {e}") from e
    data = r.json()
    return (data.get("message") or {}).get("content", "").strip()


def chat_json(prompt: str, schema: dict, system: str = "", model: str | None = None,
              num_predict: int = 1600, retries: int = 3) -> Any:
    """Gọi có ràng buộc JSON schema, thử lại và nhắc đúng tên khoá khi hỏng."""
    cfg = get_config().llm
    keys = ", ".join((schema.get("properties") or {}).keys())
    last = ""
    for attempt in range(retries):
        body = {
            "model": model or cfg.model,
            "messages": ([{"role": "system", "content": system}] if system else [])
                        + [{"role": "user", "content": prompt}],
            "stream": False,
            "think": cfg.think,
            "format": schema,
            "options": {"num_ctx": cfg.num_ctx, "num_predict": num_predict,
                        "temperature": 0.2},
        }
        try:
            r = requests.post(f"{cfg.host}/api/chat", json=body, timeout=cfg.timeout)
            r.raise_for_status()
            content = (r.json().get("message") or {}).get("content", "")
            last = content
            return json.loads(_strip_fence(content))
        except (requests.RequestException, json.JSONDecodeError):
            prompt = (f"{prompt}\n\nLan truoc tra ve khong hop le. Chi tra JSON thuan, "
                      f"khong bao ```, dung dung cac khoa: {keys}.")
            continue
    raise LLMUnavailable(f"Model khong tra duoc JSON hop le sau {retries} lan. "
                         f"Doan cuoi: {last[:200]}")
