"""Động cơ bảng điểm — nơi mọi phương pháp quy về MỘT con số.

Ba luật, và cả ba đều là kết luận rút từ việc chấm điểm sai kiểu khác:

1. **Phủ quyết là tuyệt đối.** Một veto -> KHÔNG VÀO, bất kể 19 phương pháp còn
   lại đẹp tới đâu. Điểm cao không mua được quyền phá hạn mức rủi ro.

2. **Chấm NHÂN, không chấm CỘNG.** Trung bình cộng cho phép các mặt mạnh che
   lấp một mặt yếu chí tử: "ngược xu hướng khung ngày" bị bù bởi năm chỉ báo
   nhỏ là kết quả vô nghĩa. Ta dùng trung bình nhân có trọng số, nên một hạng
   mục gần 0 sẽ kéo sập cả tích.

3. **Thiếu dữ liệu thì rời khỏi mẫu số, không bị chấm 0.** Chấm 0 cho thứ chưa
   đo được là bịa ra bằng chứng phản đối.
"""

from __future__ import annotations

import math

from qd.analysis.context import Context
from qd.analysis.registry import MethodSpec, all_methods, errored, skipped
from qd.core.config import Config
from qd.core.types import Desk, MethodResult, Scorecard, Status, Verdict


def run_methods(ctx: Context) -> list[MethodResult]:
    """Chạy toàn bộ phương pháp đang bật. Một phương pháp hỏng không làm sập lượt."""
    out: list[MethodResult] = []
    for spec in all_methods():
        missing = ctx.missing(spec.requires)
        if missing:
            out.append(skipped(spec, missing))
            continue
        try:
            out.append(spec.fn(ctx))
        except Exception as e:  # noqa: BLE001 - cô lập lỗi từng phương pháp
            out.append(errored(spec, e))
    return out


def _to_unit(score: float) -> float:
    """Đưa điểm -1..+1 về 0..1 để nhân được. 0.5 là trung tính."""
    return (max(-1.0, min(1.0, score)) + 1.0) / 2.0


def desk_score(results: list[MethodResult]) -> tuple[float, float]:
    """(điểm 0..1 của desk, tổng trọng số hiệu dụng).

    Trong nội bộ một desk dùng trung bình CỘNG có trọng số: các phương pháp
    cùng bàn là những góc nhìn bổ sung cho nhau, không phải điều kiện cần đồng
    thời. Việc "một mặt yếu kéo sập" được xử lý ở tầng giữa các desk.
    """
    from qd.analysis.registry import REGISTRY

    num = den = 0.0
    for r in results:
        if not r.counts:
            continue
        w = REGISTRY[r.key].weight * max(r.confidence, 0.05)
        num += _to_unit(r.score) * w
        den += w
    return (num / den if den else 0.5), den


def compute(ctx: Context, results: list[MethodResult] | None = None) -> Scorecard:
    cfg: Config = ctx.cfg
    results = results if results is not None else run_methods(ctx)

    vetoes = [r for r in results if r.counts and r.veto]
    notes: list[str] = []

    by_desk: dict[Desk, list[MethodResult]] = {}
    for r in results:
        by_desk.setdefault(r.desk, []).append(r)

    # --- tầng 2: gộp các desk bằng TRUNG BÌNH NHÂN có trọng số ---
    log_sum = weight_sum = 0.0
    desk_scores: dict[Desk, float] = {}
    for desk, rs in by_desk.items():
        s, eff = desk_score(rs)
        if eff <= 0:
            notes.append(f"Ban {desk.vi}: khong co phuong phap nao chay duoc.")
            continue
        desk_scores[desk] = s
        w = cfg.desk_weight(desk.value)
        # Chặn dưới 0.05 để một desk bằng 0 không làm cả tích thành 0 tuyệt đối
        # (mất khả năng phân biệt giữa "xấu" và "thảm hoạ").
        log_sum += w * math.log(max(s, 0.05))
        weight_sum += w

    raw = math.exp(log_sum / weight_sum) if weight_sum else 0.5
    score = raw * 100

    n_skip = sum(1 for r in results if r.status is Status.SKIPPED)
    n_err = sum(1 for r in results if r.status is Status.ERROR)
    if n_skip:
        notes.append(f"{n_skip} phuong phap bi bo qua vi thieu du lieu "
                     f"(khong bi tinh la phan doi).")
    if n_err:
        notes.append(f"{n_err} phuong phap loi khi chay - xem chi tiet.")

    # --- xếp kết luận ---
    if vetoes:
        verdict = Verdict.VETO
        notes.insert(0, f"{len(vetoes)} phu quyet - diem tong khong con y nghia.")
    elif score >= cfg.threshold_strong:
        verdict = Verdict.STRONG
    elif score >= cfg.threshold_ok:
        verdict = Verdict.OK
    elif score >= cfg.threshold_weak:
        verdict = Verdict.WEAK
    else:
        verdict = Verdict.NO

    card = Scorecard(
        verdict=verdict, score=round(score, 1), results=results, vetoes=vetoes,
        idea=ctx.idea,
        regime=ctx.regime.regime if ctx.regime else None,
        session=ctx.session, notes=notes,
    )
    card.desk_scores = {d.value: round(v * 100, 1) for d, v in desk_scores.items()}  # type: ignore[attr-defined]
    return card


def verify(idea, cfg: Config | None = None) -> Scorecard:
    """Đường vào chính: một ý định lệnh -> một bảng điểm."""
    from qd.core.config import get_config
    from qd.data.bundle import build
    import qd.analysis.methods  # noqa: F401 - nạp để các decorator chạy

    cfg = cfg or get_config()
    ctx = build(idea, cfg)
    return compute(ctx)
