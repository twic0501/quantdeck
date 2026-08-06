"""Luật sư của quỷ — LLM đọc bảng điểm rồi tìm cách BÁC BỎ lệnh.

Vì sao giao cho LLM đúng việc này và chỉ việc này:

- Nó KHÔNG được bỏ phiếu. Điểm số do Python tính tất định; model local chấm mỗi
  lần một khác nên điểm sẽ không so sánh được giữa các lần và không backtest được.
- Nhưng nó giỏi một việc mà bảng điểm không làm được: đọc lại toàn bộ bằng
  chứng và nói thành câu vì sao lệnh này có thể sai. Người giao dịch đang hưng
  phấn thường bỏ qua đúng phần đó.
- Prompt được viết theo hướng ĐỐI KHÁNG có chủ đích. Hỏi "lệnh này thế nào" thì
  model chiều lòng người hỏi; bắt nó phản biện thì nó lôi ra được các mâu thuẫn
  đang nằm sẵn trong bằng chứng.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from qd.core.types import Scorecard, Status

SYSTEM = (
    "Ban la truong bo phan Rui ro cua mot quy giao dich. Nhiem vu cua ban KHONG "
    "phai la dong y. Nhiem vu la tim ly do manh nhat de BAC BO lenh nay truoc khi "
    "no duoc dat. Chi duoc dung so lieu co trong bang chung duoc cung cap - tuyet "
    "doi khong bia them so. Tra loi bang tieng Viet, ngan gon, thang thung."
)

SCHEMA = {
    "type": "object",
    "properties": {
        "phan_bien": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 2, "maxItems": 4,
        },
        "diem_yeu_nhat": {"type": "string"},
        "dieu_kien_de_doi_y": {"type": "string"},
        "cau_hoi_tu_kiem": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1, "maxItems": 3,
        },
    },
    # Không đặt default cho các khoá bắt buộc: model trả sai tên khoá mà vẫn
    # validate thành công với giá trị rỗng là kiểu hỏng im lặng khó phát hiện nhất.
    "required": ["phan_bien", "diem_yeu_nhat", "dieu_kien_de_doi_y", "cau_hoi_tu_kiem"],
}


@dataclass
class DevilReview:
    arguments: list[str] = field(default_factory=list)
    weakest: str = ""
    change_mind: str = ""
    questions: list[str] = field(default_factory=list)
    error: str = ""


def _brief(card: Scorecard) -> str:
    idea = card.idea
    lines = [
        f"MA: {idea.symbol} | HUONG: {idea.direction.vi}",
        f"Entry {idea.entry:g} | SL {idea.stop:g} | TP {', '.join(f'{t:g}' for t in idea.targets) or 'chua dat'}",
        f"R:R = {idea.rr:.2f} | rui ro {idea.risk_pct}% von | khung {idea.ltf}/{idea.mtf}/{idea.htf}",
        f"REGIME: {card.regime.vi if card.regime else 'chua ro'} | PHIEN: {card.session.vi if card.session else 'chua ro'}",
        f"DIEM HE THONG: {card.score}/100 -> {card.verdict.vi}",
        "",
        "BANG CHUNG TUNG PHUONG PHAP:",
    ]
    for r in card.results:
        if r.status is not Status.OK:
            continue
        lines.append(f"\n[{r.desk.vi}] {r.name}: diem {r.score:+.2f} - {r.summary}")
        for e in r.evidence[:5]:
            mark = "+" if e.stance > 0 else ("-" if e.stance < 0 else " ")
            lines.append(f"   {mark} {e.label}: {e.detail}")
    if card.vetoes:
        lines.append("\nPHU QUYET:")
        for v in card.vetoes:
            lines.append(f"   ! {v.name}: {v.veto_reason}")
    return "\n".join(lines)


def review(card: Scorecard) -> DevilReview:
    """Chạy phản biện. Không gọi được LLM thì trả về bản có `error`, không ném."""
    from qd.llm.ollama import LLMUnavailable, available, chat_json

    if not available():
        return DevilReview(error="Ollama khong chay - bo qua phan bien. "
                                 "Bat bang: ollama serve")

    prompt = (
        f"{_brief(card)}\n\n"
        "Hay lam bon viec:\n"
        "1. phan_bien: 2-4 lap luan manh nhat de KHONG vao lenh nay. Moi lap luan "
        "phai trich so lieu cu the tu bang chung tren.\n"
        "2. diem_yeu_nhat: mot cau, mat yeu chi tu nhat cua lenh.\n"
        "3. dieu_kien_de_doi_y: dieu gi phai xay ra tren bieu do thi lenh nay moi "
        "dang vao. Noi bang muc gia hoac dieu kien do duoc.\n"
        "4. cau_hoi_tu_kiem: 1-3 cau hoi nguoi giao dich nen tu tra loi truoc khi dat lenh."
    )
    try:
        data = chat_json(prompt, SCHEMA, system=SYSTEM)
    except LLMUnavailable as e:
        return DevilReview(error=str(e))

    return DevilReview(
        arguments=[str(x) for x in (data.get("phan_bien") or [])],
        weakest=str(data.get("diem_yeu_nhat") or ""),
        change_mind=str(data.get("dieu_kien_de_doi_y") or ""),
        questions=[str(x) for x in (data.get("cau_hoi_tu_kiem") or [])],
    )
