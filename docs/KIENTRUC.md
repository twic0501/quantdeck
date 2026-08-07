# QuantDesk — Kiến trúc hệ thống

Bàn giao dịch cá nhân, **trọng tâm XAUUSD (vàng)**, chạy local hoàn toàn.
Mục tiêu: xác minh một ý định vào lệnh bằng nhiều phương pháp độc lập, rồi ra
kết luận **có số** thay vì cảm tính.

## Nguyên tắc nền

1. **Điểm số là ràng buộc, LLM chỉ diễn giải.** Mọi kết luận đi/không đi đều do
   Python tính tất định. LLM đọc lại bằng chứng để giải thích và phản biện —
   nó KHÔNG bỏ phiếu.
2. **Chấm NHÂN, không chấm CỘNG.** Một desk phản đối mạnh phải kéo sập điểm
   tổng, không được để 5 desk khác "bù" cho nó.
3. **Thiếu dữ liệu thì BỎ QUA, không chấm 0.** Phương pháp không có đủ đầu vào
   sẽ rời khỏi mẫu số, không bị tính là phản đối.
4. **Veto là tuyệt đối.** Rủi ro sai luật, sự kiện tin lớn sắp ra, R:R vô lý —
   những thứ này phủ quyết bất kể điểm đẹp đến đâu.
5. **Mọi bằng chứng phải có số.** Không có câu "xu hướng đang tốt" mà không kèm
   con số dẫn tới câu đó.

## Sáu bàn nghiệp vụ (desk)

| Desk | Trách nhiệm | Câu hỏi nó trả lời |
|---|---|---|
| 🌐 **Macro / Strategist** | regime, bối cảnh phiên, Market Profile | *Bối cảnh có ủng hộ hướng này không?* |
| 🔬 **Research (Quant)** | giả thuyết, feature, backtest | *Setup này trong quá khứ có lời không?* |
| ⚡ **Execution Desk** | order flow, slippage, TWAP/VWAP | *Vào lệnh thế nào để đỡ mất giá?* |
| 🛡 **Risk** | limit, VaR, drawdown, kill switch | *Được phép rủi ro bao nhiêu, và có đang vượt không?* |
| 📊 **Portfolio Mgmt** | phân bổ vốn giữa các chiến lược | *Lệnh này có trùng rủi ro với vị thế đang mở không?* |
| 🗄 **Data Engineering** | pipeline, lưu trữ, alt data | *Dữ liệu có sạch và mới không?* |

## Dữ liệu đầu vào (feed)

Mỗi phương pháp **khai báo** nó cần feed nào. Bộ nạp chỉ đi lấy feed có người
dùng tới. Thiếu feed → phương pháp tự rời khỏi bảng điểm.

| Feed | Nội dung | Nguồn | Áp cho vàng? |
|---|---|---|---|
| `ohlcv_ltf/mtf/htf` | Nến đa khung | Yahoo `GC=F` / `XAUUSD=X` | ✅ cốt lõi |
| `ohlcv_intraday` | Nến 5m/30m cho Market Profile | Yahoo | ✅ |
| `intermarket` | DXY, US10Y, **real yield (TIP)**, VIX, SPX | Yahoo | ✅ driver số 1 |
| `calendar` | CPI, NFP, FOMC, PPI sắp ra | Fed RSS + lịch nội bộ | ✅ |
| `cot` | Vị thế Managed Money / Commercial | CFTC | ✅ |
| `etf_flow` | Khối lượng nắm giữ quỹ GLD | Yahoo | ✅ |
| `news` | Tin RSS lọc theo vàng/USD/Fed | 8 feed đã kiểm | ✅ |
| `spread` | Spread & thanh khoản theo phiên | tính từ nến | ✅ |
| `orderbook` | Độ sâu sổ lệnh | Binance | ❌ chỉ crypto |
| `funding` / `open_interest` / `long_short_ratio` | Phái sinh | Binance | ❌ chỉ crypto |
| `fundamentals` | P/E, EPS, ROE | Yahoo / DNSE | ❌ chỉ cổ phiếu |

## Studio đã triển khai

Backend FastAPI chạy chung tick bridge, News Intelligence, noise engine, paper
engine và WebSocket. Frontend React/Vite hiện triển khai 7 khu vực cốt lõi:
Command Center, News Intelligence, Noise Radar, Strategy Arena, Paper Portfolio,
Journal và Latency Monitor. Các trang chuyên sâu bên dưới tiếp tục là bản đồ mở
rộng, không phải mô tả trạng thái hoàn thành.

Đường nóng không gọi mạng, SQLite hoặc LLM: EA MT5 gửi NDJSON vào ring buffer,
bar aggregator/noise engine cập nhật trong RAM, rồi phát snapshot mới nhất.
Parquet, News RSS, Ollama, backtest và audit chạy ngoài đường nóng.

## Bản đồ mở rộng — 12 trang

### 0. Command Center *(trang chủ)*
Cái nhìn 5 giây trước khi đặt lệnh.
- Đồng hồ phiên Á / London / NY / **overlap**, đếm ngược tới phiên kế
- Giá vàng, %thay đổi, ATR ngày, biên độ đã đi so với ATR trung bình
- Badge **REGIME** hiện tại + độ tin cậy
- Các mức chủ chốt hôm nay: PDH/PDL, VAH/VAL/POC hôm qua, Initial Balance, biên phiên Á
- Thanh **RISK**: %vốn đang rủi ro, drawdown, trạng thái kill-switch
- Sự kiện tác động cao trong 24h + đếm ngược
- 5 cảnh báo mới nhất

### 1. Trade Verifier *(trái tim hệ thống)*
- Form: hướng · entry · SL · TP1/2/3 · khối lượng · bộ khung thời gian
- Nút **Xác minh** → chạy toàn bộ phương pháp
- Kết quả: điểm 0–100, verdict, **radar 6 desk**, bảng bằng chứng từng phương pháp
- Khối **PHỦ QUYẾT** đỏ nếu có
- Panel **Luật sư của quỷ** — LLM nêu 3 lý do mạnh nhất khiến lệnh này sai
- Nút: Ghi nhật ký · Gửi sang Execution · Lưu thành kịch bản

### 2. Macro / Strategist Desk
- Bảng regime: điều kiện thoả + dải lịch sử regime 90 ngày
- **Ma trận tương quan** XAU vs DXY / US10Y / real yield / VIX / SPX (rolling 20 & 60 phiên)
- Đồ thị **real yield vs vàng** — quan hệ nghịch, driver mạnh nhất
- **COT**: net position Managed Money & Commercial + percentile 3 năm
- Dòng vốn ETF vàng
- Lịch kinh tế kèm ghi chú "vàng thường phản ứng thế nào"
- Đặc tính từng phiên với vàng

### 3. Market Profile / Order Flow
- **TPO profile** theo ngày: POC, VAH, VAL, Initial Balance, phân loại ngày (Normal / Trend / Neutral)
- **Volume Profile**: VPOC, HVN/LVN, naked POC chưa test lại
- Delta / imbalance (nơi có dữ liệu)
- **Bản đồ thanh khoản**: cụm equal highs/lows — nơi stop nằm dày
- Spread & thanh khoản theo giờ trong ngày

### 4. Research Lab (Quant)
- **Sổ giả thuyết**: mô tả · trạng thái (nháp/đang test/đã kiểm chứng/bác bỏ) · ngày
- **Feature store**: danh sách feature + IC (information coefficient) + độ ổn định
- **Backtest runner**: chọn rule → equity curve, Sharpe, max DD, win rate, expectancy, profit factor
- Walk-forward & tách out-of-sample
- **Cảnh báo overfit**: số lần thử, deflated Sharpe, PBO
- So sánh nhiều biến thể cạnh nhau

### 5. Strategy Portfolio
- Danh sách chiến lược + trọng số vốn
- Ma trận tương quan giữa các chiến lược
- Phân bổ: đều / risk-parity / Kelly phân đoạn
- Đường vốn tổng hợp vs từng chiến lược
- **Hiệu suất theo regime** — chiến lược nào ăn regime nào

### 6. Execution Desk
- Order ticket, khối lượng lấy sẵn từ Risk
- Kế hoạch vào: 1 lần · thang 3 mức · TWAP · VWAP
- Ước tính **slippage & chi phí** theo phiên và kích thước lệnh
- Mô phỏng vào-1-lần vs vào-thang: giá trung bình kỳ vọng
- Nhật ký khớp: slippage thực tế vs ước tính

### 7. Risk Monitor
- Máy tính khối lượng (vàng: 1 lot = 100 oz, 1 pip = 0.01)
- Rủi ro đang mở, tổng exposure
- **VaR 95/99** (historical + parametric), CVaR
- Đường drawdown + ngưỡng cảnh báo
- Bảng limit: rủi ro/lệnh · rủi ro/ngày · số lệnh đồng thời · max DD
- **Kill switch**: điều kiện, trạng thái, lịch sử kích hoạt
- Chế độ **news blackout** quanh sự kiện lớn

### 8. Data Pipeline
- Trạng thái từng nguồn: cập nhật lần cuối, số nến, lỗ hổng
- Chạy ingest thủ công / lịch tự động
- Kiểm chất lượng: nến thiếu, giá bất thường, trùng lặp
- Dung lượng & số bản ghi
- Cấu hình alt data (RSS, COT, ETF)

### 9. News & Sentiment
- Dòng tin lọc theo vàng / USD / Fed
- Điểm sentiment mỗi tin + tổng hợp
- Gắn thẻ tác động (cao/vừa/thấp) và hướng (tốt/xấu cho vàng)

### 10. Journal & Calibration
- Nhật ký lệnh: **verdict lúc vào vs kết quả thực tế**
- **Đồ thị hiệu chuẩn**: nhóm điểm 80–100 thắng bao nhiêu %? → hệ thống có đúng không
- Phân tích lỗi: thua vì sai regime? sai timing? SL quá gần?
- Thống kê theo phiên / regime / loại setup

### 11. Settings
- Symbol chính, khung, nguồn dữ liệu
- **Trọng số từng desk** trong bảng điểm
- Ngưỡng verdict
- Model Ollama, bật/tắt LLM
- Hạn mức rủi ro
