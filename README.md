# QuantDesk

Bàn giao dịch cá nhân chạy **local hoàn toàn**, trọng tâm **XAUUSD (vàng)**.

Bạn đưa vào một ý định vào lệnh — hướng, giá vào, cắt lỗ, chốt lời. Hệ thống
chạy **18 phương pháp phân tích độc lập** thuộc **6 bàn nghiệp vụ** của một quỹ,
rồi trả về một con số 0–100 kèm toàn bộ bằng chứng dẫn tới con số đó.

```
./quantdesk verify long 4299.6 4270 4350 4400 --log
```

```
  52.7/100   CHƯA ĐỦ CĂN CỨ — nên chờ

  MACRO  Macro / Strategist    56.5  ████████████░░░░░░░░░░
  RSRCH  Research (Quant)      27.4  ██████░░░░░░░░░░░░░░░░
  EXEC   Execution Desk        64.8  ██████████████░░░░░░░░
  RISK   Risk                  67.1  ███████████████░░░░░░░
  PORTF  Portfolio Mgmt        67.5  ███████████████░░░░░░░
  DATA   Data Engineering      75.0  ████████████████░░░░░░
```

Ở ví dụ thật trên: khung 4h đang xu hướng tăng, nhưng cấu trúc 1h là giảm
(LH + LL) và **backtest ngay tại chỗ trên 91 lần bối cảnh tương tự cho kỳ vọng
−0.58R**. Bàn Research kéo điểm tổng xuống. Đó là điều một bảng chỉ báo thông
thường không nói cho bạn biết.

## Năm nguyên tắc

1. **Điểm số là ràng buộc, LLM chỉ diễn giải.** Mọi kết luận đi/không đi do
   Python tính tất định. LLM đọc lại bằng chứng để phản biện — nó **không bỏ phiếu**.
   Model local chấm mỗi lần một khác, nên điểm do nó chấm sẽ không so sánh được
   giữa các lần và không backtest được.
2. **Chấm NHÂN, không chấm CỘNG.** Trung bình cộng cho phép năm chỉ báo nhỏ bù
   cho một mặt yếu chí tử. Điểm tổng là trung bình **nhân** có trọng số giữa các
   bàn, nên một bàn gần 0 kéo sập cả tích.
3. **Thiếu dữ liệu thì rời khỏi mẫu số, không bị chấm 0.** Chấm 0 cho thứ chưa
   đo được là bịa ra bằng chứng phản đối.
4. **Phủ quyết là tuyệt đối.** R:R dưới ngưỡng, SL nằm trong nhiễu ATR, tin lớn
   sắp ra, vượt hạn mức rủi ro — một veto là không vào, bất kể điểm đẹp tới đâu.
5. **Mọi bằng chứng phải có số.** Không có câu "xu hướng đang tốt" mà không kèm
   con số dẫn tới câu đó.

## Cài đặt

Không cần API key nào.

```bash
cd ~/QuantDesk
./quantdesk doctor      # lần đầu tự tạo venv, rồi kiểm tra mọi nguồn dữ liệu
```

Muốn có phần phản biện của LLM thì bật Ollama (`ollama serve`). Không có cũng
chạy bình thường, chỉ thiếu phần đó.

## Lệnh

| Lệnh | Việc |
|---|---|
| `./quantdesk verify <long\|short> <entry> <sl> [tp...]` | Xác minh một ý định vào lệnh |
| `./quantdesk desk` | Regime · phiên · Market Profile · biên độ từng phiên |
| `./quantdesk news` | Tin đã lọc + sắc thái + lịch sự kiện |
| `./quantdesk journal list\|open\|close\|stats\|show\|tags` | Nhật ký giao dịch |
| `./quantdesk methods` | Liệt kê 18 phương pháp và dữ liệu từng cái cần |
| `./quantdesk doctor` | Kiểm tra sức khoẻ mọi nguồn dữ liệu |
| `./quantdesk serve [--lan]` | Chạy AI Studio, WebSocket và MT5 tick bridge |
| `./quantdesk setup mt5` | Hướng dẫn/kiểm tra kết nối MT5 demo |
| `./quantdesk news watch` | Theo dõi News Intelligence tự làm mới |
| `./quantdesk arena run` | Mở vòng nghiên cứu sáu vai AI an toàn |
| `./quantdesk paper status` | Trạng thái danh mục mô phỏng |
| `./quantdesk replay ticks.ndjson` | Phát lại tick tất định để kiểm thử |

Cờ hữu ích cho `verify`: `-s SYMBOL` · `-r 0.5` (% vốn) · `--brief` (ẩn bằng
chứng chi tiết) · `--no-llm` · `--log` (ghi nhật ký).

## Sáu bàn, 18 phương pháp

| Bàn | Phương pháp |
|---|---|
| 🌐 **Macro / Strategist** | regime có ủng hộ hướng lệnh · vị trí giá so với vùng giá trị · chất lượng thời điểm theo phiên · liên thị trường (DXY, lợi suất, VIX) · sắc thái tin tức · rủi ro sự kiện sắp ra ⛔ |
| 🔬 **Research (Quant)** | cấu trúc đỉnh đáy BOS/CHoCH · động lượng và phân kỳ · đồng thuận đa khung · **biên lợi thế thống kê** |
| ⚡ **Execution** | chất lượng mức giá vào · bản đồ thanh khoản và chi phí trượt giá |
| 🛡 **Risk** | R:R ⛔ · chất lượng điểm dừng lỗ ⛔ · kích thước lệnh ⛔ · kill switch ⛔ |
| 📊 **Portfolio** | trùng lặp rủi ro với vị thế đang mở ⛔ |
| 🗄 **Data** | độ tươi và độ sạch của dữ liệu ⛔ |

⛔ = có quyền phủ quyết.

**Phương pháp đáng chú ý nhất là `stat_edge`.** Nó không dùng luật có sẵn: nó
tìm mọi thời điểm trong lịch sử của chính mã đó có bối cảnh giống hiện tại
(cùng phía EMA50, RSI cùng vùng, ADX cùng mức), mô phỏng đúng lệnh bạn định vào
với cùng bội số ATR cho SL/TP, rồi báo tỉ lệ thắng và kỳ vọng theo R — kèm sai
số chuẩn để bạn biết mẫu có đủ lớn không. Nến chạm cả SL lẫn TP trong cùng một
cây thì **tính là thua**: nến không cho biết cái nào đến trước, và giả định lạc
quan là cách làm đẹp backtest một cách giả tạo.

## Nhật ký giao dịch và hiệu chuẩn

Nhật ký không phải sổ ghi chép, nó là **bài kiểm tra của chính hệ thống**.
Mỗi lần `verify --log`, toàn bộ bảng điểm được lưu lại. Khi đóng lệnh, bạn có:

```
HIỆU CHUẨN — điểm chấm có dự báo đúng không?
  Nhóm điểm     Số lệnh   Tỉ lệ thắng   Trung bình R
  0-45 rất yếu     1          0%            -1.00
  45-58 yếu        3         33%            -0.08
  58-72 khá        2         50%            +0.10
  72-100 mạnh      3        100%            +2.43
```

Nhóm điểm cao **phải** thắng nhiều hơn nhóm điểm thấp. Nếu không, bảng điểm
đang *mô tả* chứ không *dự báo*, và trọng số trong `config.yaml` cần chỉnh.

Kèm bảng **lỗi hay lặp** (10 nhãn cố định: `fomo`, `nguoc_regime`, `sl_qua_gan`,
`doi_sl`, `go_lo`…) để biết mình thua vì đâu, không phải vì "xui".

```bash
./quantdesk verify long 4299.6 4270 4350 --log   # -> ghi lệnh #1
./quantdesk journal open 1                        # khi vào lệnh thật
./quantdesk journal close 1 4352 --reason tp      # -> +1.77R
./quantdesk journal stats
```

## Nguồn dữ liệu (miễn phí, không cần key)

| Thị trường | Nguồn | Ghi chú |
|---|---|---|
| Vàng, forex, cổ phiếu Mỹ, chỉ số | Yahoo Finance | `GC=F` cho vàng |
| Crypto | Binance public API | kèm funding, OI, order book |
| Cổ phiếu Việt Nam | DNSE chart API | HOSE/HNX |
| Tin tức | Google News RSS theo truy vấn + Fed/CNBC/MarketWatch/Mining.com | |
| Lịch sự kiện | Suy từ quy luật công bố NFP/CPI/PPI + bảng FOMC | |

Khung 4h được **gộp từ khung 1h** vì Yahoo không cung cấp sẵn.

### Hai bẫy đã đo được, đừng mất thời gian chẩn đoán lại

**Yahoo Finance trả 429 vì User-Agent, không phải vì rate limit.** Gửi UA Chrome
đầy đủ → 429 ngay lần gọi đầu tiên, kể cả từ tiến trình sạch. Gửi UA trần
`"Mozilla/5.0"` → 200, không cần cookie nào. Rất dễ chẩn đoán nhầm thành "IP bị
chặn" rồi đi tìm proxy vô ích. `YahooSession` thử lần lượt một danh sách UA và
nhớ cái vừa chạy được.

**Feed RSS có thể đứng yên mà vẫn trả HTTP 200.** Feed WSJ Markets trả đủ 20
mục, đúng định dạng, nhưng mục mới nhất đề ngày 27/01/2025 — cũ hơn 13.000 giờ.
Kiểm mã trạng thái thì tưởng nguồn còn sống. Vì vậy `qd doctor` báo **tuổi mục
mới nhất** của từng feed, và bộ lọc tin có ngưỡng tuổi cứng 72 giờ.

## Thêm một phương pháp phân tích

Tạo file trong `qd/analysis/methods/`, thêm một dòng import vào `__init__.py`
của thư mục đó. Không phải sửa bảng điểm, CLI, hay bộ nạp dữ liệu.

```python
@method("ten_khoa", "Tên hiển thị", Desk.RESEARCH,
        requires=(Feed.OHLCV_MTF, Feed.NEWS), weight=1.2, can_veto=False)
def ten_khoa(ctx: Context):
    """Docstring giải thích vì sao phương pháp này đáng tin."""
    ...
    return ok(ten_khoa.spec, score, "tóm tắt", [Evidence("nhãn", "chi tiết có số", +1)])
```

`requires` là hợp đồng: thiếu feed nào thì phương pháp tự bị đánh `SKIPPED` và
rời khỏi mẫu số, thay vì bị chấm 0 và kéo oan điểm tổng.

## Cấu trúc

```
qd/
  core/       types.py (Desk, Feed, TradeIdea, MethodResult, Scorecard) · config.py
  data/       http.py (UA/cookie/cache) · symbols.py · providers.py · bundle.py · crypto.py
  analysis/   indicators.py · regime.py · profile.py (Market Profile) · sessions.py
              registry.py · context.py · methods/*.py
  news/       feeds.py · rss.py · sentiment.py · calendar.py
  llm/        ollama.py · devil.py (luật sư của quỷ)
  verdict/    scorecard.py (động cơ chấm) · report.py
  journal/    db.py (SQLite + hiệu chuẩn)
  realtime/   MT5 TCP ingest · ring buffer · online bars · Parquet writer
  arena/      Strategy DSL · conservative backtest · six-role orchestrator
  paper/      mô phỏng bid/ask thật, không có API gửi lệnh live
  studio/     hợp đồng dữ liệu · audit store · FastAPI/WebSocket
web/          React/TypeScript/Vite dashboard
mt5/          QuantDeskBridge.mq5
docs/KIENTRUC.md    kiến trúc đầy đủ + bản đồ 12 trang giao diện
```

## AI Studio local

```bash
./quantdesk serve             # http://127.0.0.1:8765
./quantdesk serve --lan       # hiện pairing code, dùng được từ điện thoại cùng LAN
```

Studio có Command Center, News Intelligence, Noise Radar, Strategy Arena,
Paper Portfolio, audit journal và latency monitor. AI chỉ sinh DSL đã giới hạn;
Risk Judge và cổng backtest là mã tất định. Không module nào có API gửi lệnh
thật. Xem [hướng dẫn MT5](docs/MT5_SETUP.md) để nhận tick XAUUSD từ demo account.

Các phần dữ liệu vẫn chưa nối: COT (vị thế CFTC), dòng vốn ETF vàng và order
book cho vàng (không có nguồn miễn phí).

Cấu hình toàn bộ nằm ở `config.yaml` — trọng số từng bàn, ngưỡng verdict, hạn
mức rủi ro, model Ollama.
