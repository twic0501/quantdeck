"""Nạp mọi module phương pháp để decorator `@method` kịp đăng ký.

Thêm phương pháp mới: tạo file trong thư mục này rồi thêm một dòng import dưới đây.
"""

from qd.analysis.methods import (  # noqa: F401
    execution_desk,
    macro,
    news_desk,
    portfolio_data,
    research,
    risk_desk,
)
