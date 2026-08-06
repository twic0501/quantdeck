"""Sổ đăng ký phương pháp phân tích.

Thêm một phương pháp mới = viết một hàm + gắn decorator `@method(...)`.
Không phải sửa bảng điểm, không phải sửa CLI, không phải sửa bộ nạp dữ liệu.

Mỗi phương pháp KHAI BÁO feed nó cần. Hai hệ quả:
  1. Bộ nạp chỉ đi lấy feed thực sự có người dùng.
  2. Thiếu feed -> phương pháp bị đánh SKIPPED và rời khỏi mẫu số của bảng
     điểm, thay vì bị chấm 0 và kéo oan điểm tổng xuống.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from qd.core.types import Desk, Feed, MethodResult, Status

MethodFn = Callable[["Context"], MethodResult]  # noqa: F821


@dataclass
class MethodSpec:
    key: str
    name: str
    desk: Desk
    requires: tuple[Feed, ...]
    fn: MethodFn
    weight: float = 1.0        # trọng số trong nội bộ desk
    enabled: bool = True
    can_veto: bool = False
    doc: str = ""


REGISTRY: dict[str, MethodSpec] = {}


def method(
    key: str,
    name: str,
    desk: Desk,
    requires: tuple[Feed, ...] = (),
    weight: float = 1.0,
    can_veto: bool = False,
):
    def deco(fn: MethodFn) -> MethodFn:
        if key in REGISTRY:
            raise ValueError(f"Phuong phap trung khoa: {key}")
        REGISTRY[key] = MethodSpec(
            key=key, name=name, desk=desk, requires=requires,
            fn=fn, weight=weight, can_veto=can_veto,
            doc=(fn.__doc__ or "").strip(),
        )
        # Gắn spec lên chính hàm để thân hàm dựng kết quả mà không phải
        # nhắc lại key/name/desk lần thứ hai (nguồn sai lệch kinh điển).
        fn.spec = REGISTRY[key]  # type: ignore[attr-defined]
        return fn

    return deco


def all_methods(desk: Desk | None = None) -> list[MethodSpec]:
    items = [m for m in REGISTRY.values() if m.enabled]
    if desk is not None:
        items = [m for m in items if m.desk is desk]
    return sorted(items, key=lambda m: (m.desk.value, m.key))


def required_feeds() -> set[Feed]:
    """Hợp của mọi feed mà các phương pháp đang bật cần tới."""
    out: set[Feed] = set()
    for m in all_methods():
        out.update(m.requires)
    return out


def skipped(spec: MethodSpec, missing: list[Feed]) -> MethodResult:
    names = ", ".join(f.value for f in missing)
    return MethodResult(
        key=spec.key, name=spec.name, desk=spec.desk,
        status=Status.SKIPPED,
        summary=f"Bo qua - thieu du lieu: {names}",
    )


def errored(spec: MethodSpec, exc: Exception) -> MethodResult:
    return MethodResult(
        key=spec.key, name=spec.name, desk=spec.desk,
        status=Status.ERROR,
        summary=f"Loi khi chay: {type(exc).__name__}: {exc}",
    )


def ok(spec: MethodSpec, score: float, summary: str, evidence=None,
       confidence: float = 1.0, veto: bool = False, veto_reason: str = "",
       **detail) -> MethodResult:
    """Helper dựng kết quả. Ghim score và confidence vào miền hợp lệ."""
    return MethodResult(
        key=spec.key, name=spec.name, desk=spec.desk, status=Status.OK,
        score=max(-1.0, min(1.0, float(score))),
        confidence=max(0.0, min(1.0, float(confidence))),
        summary=summary,
        evidence=list(evidence or []),
        veto=veto, veto_reason=veto_reason,
        detail=detail,
    )
