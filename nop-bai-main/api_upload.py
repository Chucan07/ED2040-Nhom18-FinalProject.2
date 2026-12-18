from datetime import datetime
from urllib.parse import quote
from urllib.parse import unquote

from server6 import (
    MAX_UPLOAD_SIZE,
    get_pending_marker,
    get_session_user,
    get_shared_assignment,
    get_storage_directory,
    get_submissions,
    has_task_access,
    parse_deadline,
    send_json,
)


def handle_post(self, path):
    if path != "/api/upload":
        send_json(self, 404, {"error": "Không tìm thấy chức năng nộp bài."})
        return
    user = get_session_user(self)
    try:
        content_length = int(self.headers.get("Content-Length", "0"))
    except ValueError:
        send_json(self, 400, {"error": "Kích thước file không hợp lệ."})
        return
    if content_length <= 0 or content_length > MAX_UPLOAD_SIZE:
        send_json(self, 413, {"error": "File phải nhỏ hơn hoặc bằng 25 MB."})
        return
    task_id = self.headers.get("X-Task-Id", "")
    owner = unquote(self.headers.get("X-Owner", ""))
    original_name = unquote(self.headers.get("X-File-Name", ""))
    deadline = self.headers.get("X-Deadline", "")
    deadline_time = self.headers.get("X-Deadline-Time", "")
    requested_attempt = self.headers.get("X-Attempt", "")
    if not has_task_access(self, user, task_id, owner):
        send_json(self, 403, {"error": "Bạn chỉ được nộp bài cho công việc của mình."})
        return
    assignment = get_shared_assignment(self, task_id)
    if assignment:
        deadline = str(assignment[0].get("deadline", ""))
        deadline_time = str(assignment[0].get("deadlineTime") or "23:59")
    if requested_attempt and (
        not requested_attempt.isdecimal()
        or not 1 <= int(requested_attempt) <= 9999
    ):
        send_json(self, 400, {"error": "Lượt nộp không hợp lệ."})
        return
    try:
        deadline_at = parse_deadline(deadline, deadline_time)
        directory = get_storage_directory(task_id, owner)
    except ValueError as error:
        send_json(self, 400, {"error": str(error)})
        return
    safe_name = original_name.replace("\\", "/").rsplit("/", 1)[-1]
    safe_name = "".join(
        character for character in safe_name
        if character.isalnum() or character in "._- "
    ).strip(" .")
    if not safe_name or len(safe_name) > 180:
        send_json(self, 400, {"error": "Tên file không hợp lệ hoặc quá dài."})
        return
    encoded_name = quote(safe_name, safe="._-")
    if len(encoded_name) > 220:
        send_json(self, 400, {"error": "Tên file sau khi mã hóa quá dài."})
        return
    try:
        directory.mkdir(parents=True, exist_ok=True)
        current_submissions = get_submissions(directory, deadline, deadline_time)
        next_file_attempt = max(
            (submission["attempt"] for submission in current_submissions),
            default=0,
        ) + 1
        attempt = int(requested_attempt) if requested_attempt else next_file_attempt
        if attempt < next_file_attempt:
            send_json(self, 409, {"error": "Lượt nộp này đã được sử dụng. Hãy tải lại trang."})
            return
        stored_name = "lan-%04d-%s" % (
            attempt,
            encoded_name,
        )
        file_path = directory / stored_name
        with file_path.open("xb") as file_stream:
            remaining = content_length
            while remaining > 0:
                chunk = self.rfile.read(min(64 * 1024, remaining))
                if not chunk:
                    raise OSError("Kết nối bị ngắt giữa lúc tải file.")
                file_stream.write(chunk)
                remaining -= len(chunk)
        pending_marker = get_pending_marker(directory, stored_name)
        with pending_marker.open("xb"):
            pass
        submitted_at = datetime.now().astimezone()
        result = {
            "attempt": attempt,
            "stored_name": stored_name,
            "original_name": safe_name,
            "submitted_at": submitted_at.isoformat(timespec="seconds"),
            "late": submitted_at > deadline_at,
            "size": content_length,
            "saved": False,
        }
    except OSError as error:
        if "file_path" in locals() and file_path.exists():
            try:
                file_path.unlink()
            except OSError as cleanup_error:
                print("Không thể dọn file tải lên chưa hoàn tất: %s" % cleanup_error)
        if "pending_marker" in locals() and pending_marker.exists():
            try:
                pending_marker.unlink()
            except OSError as cleanup_error:
                print("Không thể dọn trạng thái file tải lên: %s" % cleanup_error)
        print("Không thể lưu file bài nộp: %s" % error)
        send_json(self, 500, {"error": "Không lưu được file vào thư mục nộp bài."})
        return
    send_json(self, 201, result)

