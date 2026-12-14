# Hệ thống Quản lý và Nhắc lịch Nộp Bài tập Nhóm (ED2040 - Nhóm 18)

## 1. Mục tiêu
- Xây dựng ứng dụng web bằng Python giúp tự động hóa việc quản lý bài tập nhóm: nhập danh sách lớp, giao việc (Riêng hoặc Chung), nhắc deadline qua email và tổng hợp điểm.
- Đơn giản hóa việc truy cập: Nhóm trưởng đăng nhập bằng Gmail + mã OTP; thành viên chỉ cần nhập mã PIN 6 chữ số và nhập Gmail để xem công việc và nộp bài.

## 2. Thành viên nhóm 18
- **Phạm Vũ Quỳnh Anh (MSSV: 202511885) – Trưởng nhóm:** Xây dựng, phát triển máy chủ (`server.py`, `server6.py`), tham gia phát triển giao diện (`index.html`), xử lý dữ liệu và kiểm thử.
- **Đặng Chúc An (MSSV: 202511881) – Thành viên:** Xây dựng giao diện (`index.html`), cùng phát triển máy chủ (`server.py`, `server6.py`), cấu hình gửi email (`setup_gmail.py`), kiểm thử và quản lý GitHub.

## 3. Cấu trúc thư mục
```text
ED2040-Nhom18-FinalProject.2/
├── README.md               # Tài liệu tổng quan và hướng dẫn chạy chương trình
├── .gitignore              # Loại trừ __pycache__, .venv và tệp cấu hình mật khẩu
├── server6.py              # Máy chủ web chính (xử lý API, import danh sách lớp, gửi email & nộp bài)
├── server.py               # Phiên bản máy chủ cơ bản
├── setup_gmail.py          # Script cấu hình tài khoản Gmail SMTP bảo mật
├── index.html              # Giao diện web chính
├── group_data.json         # Dữ liệu mẫu: thành viên, công việc & điểm
├── email_schedules.json    # Lịch gửi email nhắc hạn tự động
└── nop_bai/                # Thư mục lưu bài làm sinh viên nộp lên
