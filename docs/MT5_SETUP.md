# Kết nối MT5 demo với QuantDesk

QuantDesk chỉ đọc tick và paper trade. `QuantDeskBridge.mq5` không chứa hàm gửi
lệnh broker.

## 1. Cài MetaTrader 5

MetaTrader chạy trên Linux qua Wine. Hướng dẫn chính thức hỗ trợ script tự động
cho Ubuntu, Debian, Mint và Fedora; Arch Linux cần Wine/multilib theo cách của
hệ thống rồi chạy bộ cài MT5. Tài liệu chính thức:
https://www.metatrader5.com/en/terminal/help/start_advanced/install_linux

Đăng nhập một tài khoản **demo** có symbol vàng. Tên symbol tùy broker, ví dụ
`XAUUSD`, `GOLD` hoặc `XAUUSD.a`.

## 2. Compile bridge

1. Mở MetaEditor từ terminal MT5.
2. Tạo Expert Advisor và chép nội dung `mt5/QuantDeskBridge.mq5`.
3. Compile, sau đó gắn EA vào chart symbol vàng.
4. Giữ `QuantDeskSymbol=XAUUSD`; EA sẽ chuẩn hóa tên broker về tên này.

EA dùng `OnTick`, gửi một dòng JSON cho mỗi tick đến `127.0.0.1:15555`. Tham
khảo sự kiện chính thức: https://www.mql5.com/en/docs/event_handlers/ontick

## 3. Khởi động

```bash
./quantdesk serve
./quantdesk setup mt5
```

Mở http://127.0.0.1:8765. Badge feed chuyển từ `waiting` sang `live` khi tick
đầu tiên tới. Muốn xem từ điện thoại cùng Wi-Fi:

```bash
./quantdesk serve --lan
```

Nhập pairing code 6 số đang hiện trên terminal. Studio không mở Internet mặc
định và token chỉ tồn tại trong phiên chạy hiện tại.

## Chẩn đoán

- `Bridge CHUA CHAY`: chạy Studio trước rồi chờ EA reconnect tối đa một giây.
- Feed `stale`: kiểm tra thị trường đang mở và chart đúng symbol.
- Sequence gap tăng: EA/terminal bị nghẽn; giữ chart chỉ chạy bridge tối giản.
- Không có tin: chạy `./quantdesk news` và `./quantdesk doctor`; nguồn lỗi không
  làm sập Studio, nhưng sẽ xuất hiện trong audit.
