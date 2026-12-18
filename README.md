# Hệ thống Quản lý và Nhắc lịch Nộp Bài tập Nhóm (ED2040 - Nhóm 18)

## 1. Mục tiêu
- Xây dựng ứng dụng web bằng Python giúp tự động hóa việc quản lý bài tập nhóm: nhập danh sách lớp, giao việc (Riêng hoặc Chung), nhắc deadline qua email và tổng hợp điểm.
- Đơn giản hóa việc truy cập: Nhóm trưởng đăng nhập bằng Gmail + mã OTP; thành viên chỉ cần nhập mã PIN 6 chữ số.

## 2. Thành viên nhóm 18
- Phạm Vũ Quỳnh Anh (MSSV: 202511885) – Trưởng nhóm: Xây dựng (server.py), xử lý dữ liệu, kiểm thử.
- Đặng Chúc An (MSSV: 202511881) – Thành viên: Giao diện (index.html), xây dựng chương trình, kiểm thử, quản lý GitHub.

## 3. Cấu trúc thư mục
text
ED2040-Nhom18-FinalProject/nop-bai-main/
server.py               # Điểm khởi chạy máy chủ
server6.py              # Tương thích ngược, gom module và khởi tạo máy chủ HTTP
server_settings.py      # Cấu hình, giới hạn, khóa và trạng thái dùng chung
server_data.py          # Dự án, thành viên, phiên đăng nhập và lưu dữ liệu nhóm
server_storage.py       # Danh sách lớp, tệp bài nộp và thư mục lưu trữ
server_email.py         # SMTP/Resend, giới hạn gửi và lịch nhắc
http_utils.py           # Đọc JSON yêu cầu và trả JSON
legacy_projects.py      # Các hàm dự án cũ còn giữ để tương thích
api_auth.py             # Đăng nhập, đăng xuất và mã PIN
api_projects.py         # Tạo và chọn dự án
api_groups.py           # Dữ liệu nhóm và công việc
api_roster.py           # Nhập danh sách lớp
api_notifications.py    # Gửi thông báo và đồng bộ lịch email
api_upload.py           # Tải bài nộp lên
api_get.py              # Các yêu cầu đọc dữ liệu và giao diện
api_put.py              # Các yêu cầu lưu bài nộp và danh sách lớp
api_delete.py           # Các yêu cầu xóa dự án, bài nộp và danh sách lớp
roster_parser.py        # Đọc danh sách lớp từ CSV, Excel và Word
validation.py           # Quy tắc kiểm tra dữ liệu dùng chung
setup_gmail.py          # Script cấu hình tài khoản Gmail SMTP
index.html              # Giao diện web chính
manifest.webmanifest    # Cấu hình web app
EMAIL_NOTIFICATIONS.md  # Hướng dẫn cài đặt gửi email
group_data.json         # Dữ liệu nhóm, thành viên, công việc & điểm
email_schedules.json    # Lịch gửi email nhắc hạn tự động
danh_sach_lop/          # Chứa file danh sách sinh viên mẫu
nop_bai/                # Thư mục lưu bài làm sinh viên nộp lên
tests/                  # Mã nguồn kiểm thử

Chạy ứng dụng từ thư mục `nop-bai-main`:

```bash
python3 server.py
```

## Link công khai trong email

Khi máy chủ được triển khai tại một địa chỉ HTTPS công khai, đặt biến môi trường
`PUBLIC_BASE_URL` thành origin của trang (ví dụ `https://ten-mien-cua-ban`) trước
khi khởi động máy chủ. Link trong email giao việc, nhắc hạn và thông báo bài nộp
sẽ dùng địa chỉ này. Nếu không đặt biến, giao diện dùng origin đang mở trong
trình duyệt; các email tự động từ máy chủ không kèm link. Địa chỉ `127.0.0.1`
chỉ truy cập được trên chính máy chủ.
