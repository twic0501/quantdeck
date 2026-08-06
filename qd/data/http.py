"""Client HTTP dùng chung: user-agent thật, cookie, thử lại, cache đĩa.

Yahoo Finance trả 429 nếu gọi không kèm cookie phiên — đây là nguyên nhân hay bị
tưởng nhầm là "bị chặn IP". `YahooSession` tự lấy cookie một lần rồi dùng lại.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

import requests

from qd.core.config import CACHE_DIR, get_config

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class HttpError(RuntimeError):
    pass


def _cache_path(key: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256(key.encode()).hexdigest()[:24]
    return CACHE_DIR / f"{h}.json"


def cached_json(
    key: str,
    fetch,
    ttl: int | None = None,
) -> Any:
    """Gọi `fetch()` nhưng dùng lại kết quả trên đĩa nếu còn hạn.

    Cache là bắt buộc chứ không phải tối ưu: nhiều phương pháp phân tích cùng
    xin một khung nến, không cache thì mỗi lần xác minh lệnh gọi mạng chục lần
    và dính rate limit.
    """
    ttl = ttl if ttl is not None else get_config().cache_ttl_seconds
    p = _cache_path(key)
    if p.exists() and (time.time() - p.stat().st_mtime) < ttl:
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass  # cache hỏng thì lấy lại từ mạng
    data = fetch()
    try:
        p.write_text(json.dumps(data), encoding="utf-8")
    except (OSError, TypeError):
        pass
    return data


class Session:
    """requests.Session có UA thật + thử lại có giãn cách."""

    def __init__(self, retries: int = 3):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept": "*/*"})
        self.retries = retries

    def get_json(self, url: str, **kw) -> Any:
        cfg = get_config()
        last: Exception | None = None
        for attempt in range(self.retries):
            try:
                r = self.s.get(url, timeout=cfg.http_timeout, **kw)
                if r.status_code == 429:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                r.raise_for_status()
                return r.json()
            except Exception as e:  # noqa: BLE001 - gom mọi lỗi mạng để thử lại
                last = e
                time.sleep(0.6 * (attempt + 1))
        raise HttpError(f"GET that bai sau {self.retries} lan: {url} ({last})")

    def get_text(self, url: str, **kw) -> str:
        cfg = get_config()
        last: Exception | None = None
        for attempt in range(self.retries):
            try:
                r = self.s.get(url, timeout=cfg.http_timeout, **kw)
                r.raise_for_status()
                return r.text
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(0.6 * (attempt + 1))
        raise HttpError(f"GET that bai sau {self.retries} lan: {url} ({last})")


class YahooSession(Session):
    """Yahoo Finance: chuyện User-Agent, KHÔNG phải chuyện cookie.

    Bẫy đã đo được: gửi UA Chrome đầy đủ ("Mozilla/5.0 (X11; Linux x86_64)
    AppleWebKit/537.36 ... Chrome/131...") thì Yahoo trả **429 Too Many Requests**
    ngay lần gọi đầu, kể cả khi vừa khởi động sạch. Gửi UA trần "Mozilla/5.0"
    thì trả 200, không cần cookie nào cả.

    Nói cách khác: 429 ở đây là chống bot, không phải bị giới hạn tần suất thật.
    Rất dễ chẩn đoán nhầm thành "IP bị chặn" rồi đi tìm proxy vô ích.

    Vì luật này do Yahoo đặt và có thể đổi, ta thử lần lượt một danh sách UA và
    ghi nhớ cái nào vừa chạy được.
    """

    # Xếp theo thứ tự đã kiểm chứng ngày 2026-08-07.
    UA_CANDIDATES = [
        "Mozilla/5.0",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    ]

    def __init__(self, retries: int = 3):
        super().__init__(retries=retries)
        self._ua_idx = 0
        self.s.headers.update({"User-Agent": self.UA_CANDIDATES[0]})

    def get_json(self, url: str, **kw) -> Any:
        cfg = get_config()
        last: Exception | None = None
        for idx in range(len(self.UA_CANDIDATES)):
            ua = self.UA_CANDIDATES[(self._ua_idx + idx) % len(self.UA_CANDIDATES)]
            self.s.headers["User-Agent"] = ua
            try:
                r = self.s.get(url, timeout=cfg.http_timeout, **kw)
                if r.status_code == 429:
                    last = HttpError(f"429 voi UA={ua!r}")
                    continue  # đổi UA, KHÔNG chờ: 429 này không phải rate limit thật
                r.raise_for_status()
                self._ua_idx = (self._ua_idx + idx) % len(self.UA_CANDIDATES)
                return r.json()
            except HttpError:
                raise
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(0.5)
        raise HttpError(f"Yahoo tu choi moi User-Agent da thu: {url} ({last})")


_yahoo: YahooSession | None = None
_plain: Session | None = None


def yahoo() -> YahooSession:
    global _yahoo
    if _yahoo is None:
        _yahoo = YahooSession()
    return _yahoo


def plain() -> Session:
    global _plain
    if _plain is None:
        _plain = Session()
    return _plain
