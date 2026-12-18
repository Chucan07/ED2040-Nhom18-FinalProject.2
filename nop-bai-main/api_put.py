from datetime import datetime
from urllib.parse import parse_qs
from urllib.parse import urlsplit
import re

from server6 import (
    GROUP_DATA_LOCK,
    SAFE_STORED_NAME,
    get_pending_marker,
    get_roster_upload_root,
    get_session_user,
    get_storage_directory,
    has_task_access,
    is_creator,
    notify_submission_saved,
    read_group_data,
    request_is_same_origin,
    save_roster_file,
    send_json,
)


def handle_request(self):
    parsed_url = urlsplit(self.path)
    if parsed_url.path == "/api/roster/file":
        if not request_is_same_origin(self):
            send_json(self, 403, {"error": "Chỉ nhận yêu cầu từ trang web này."})
            return
        user = get_session_user(self)
        if not is_creator(user):
            send_json(self, 403, {"error": "Chỉ người quản lý được lưu tệp danh sách lớp."})
            return
        stored_name = parse_qs(parsed_url.query).get("file", [""])[0]
        try:
            save_roster_file(stored_name, get_roster_upload_root(user))
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        except FileNotFoundError as error:
            send_json(self, 404, {"error": str(error)})
            return
        except OSError as error:
            print("Không thể lưu cố định tệp danh sách lớp: %s" % error)
            send_json(self, 500, {"error": "Không lưu cố định được tệp danh sách lớp."})
            return
        send_json(self, 200, {"ok": True, "saved": True})
        return

    if parsed_url.path != "/api/submission":
        send_json(self, 404, {"error": "Không tìm thấy chức năng lưu bài nộp."})
        return
    user = get_session_user(self)

    query = parse_qs(parsed_url.query)
    task_id = query.get("task_id", [""])[0]
    owner = query.get("owner", [""])[0]
    stored_name = query.get("file", [""])[0]
    if not has_task_access(self, user, task_id, owner):
        send_json(self, 403, {"error": "Bạn chỉ được lưu bài nộp của mình."})
        return
    try:
        directory = get_storage_directory(task_id, owner)
    except ValueError as error:
        send_json(self, 400, {"error": str(error)})
        return
    if not SAFE_STORED_NAME.fullmatch(stored_name):
        send_json(self, 400, {"error": "Tên file không hợp lệ."})
        return

    file_path = directory / stored_name
    if file_path.is_symlink():
        send_json(self, 400, {"error": "Đường dẫn file không hợp lệ."})
        return
    resolved_path = file_path.resolve()
    if not resolved_path.is_relative_to(directory) or not resolved_path.is_file():
        send_json(self, 404, {"error": "Không tìm thấy file bài nộp."})
        return
    pending_marker = get_pending_marker(directory, stored_name)
    if pending_marker.is_symlink():
        send_json(self, 400, {"error": "Trạng thái file không hợp lệ."})
        return
    if pending_marker.is_file():
        try:
            pending_marker.unlink()
        except OSError as error:
            print("Không thể lưu cố định file bài nộp: %s" % error)
            send_json(self, 500, {"error": "Không lưu cố định được file bài nộp."})
            return
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
            task = next((
                item for item in group_data["tasks"]
                if isinstance(item, dict) and item.get("id") == task_id
            ), None)
        if task:
            submitter_name = str(user.get("name", task.get("owner", "Người nộp"))) if user else str(task.get("owner", "Người nộp"))
            submitter_email = str(user.get("email", "")).strip() if user else str(task.get("ownerEmail", "")).strip()
            submitted_at = datetime.fromtimestamp(resolved_path.stat().st_mtime).astimezone().isoformat(timespec="seconds")
            try:
                deadline_at = datetime.fromisoformat(task["deadline"] + "T" + str(task.get("deadlineTime", "23:59")))
            except (KeyError, ValueError):
                deadline_at = None
            submitted_dt = datetime.fromisoformat(submitted_at)
            if deadline_at is not None:
                if submitted_dt.tzinfo is not None and deadline_at.tzinfo is None:
                    deadline_at = deadline_at.replace(tzinfo=submitted_dt.tzinfo)
            attempt_match = re.match(r"^lan-(\d{4})-", stored_name)
            attempt = int(attempt_match.group(1)) if attempt_match else 1
            submission = {
                "attempt": attempt,
                "submitted_at": submitted_at,
                "late": deadline_at is not None and datetime.fromisoformat(submitted_at) > deadline_at,
            }
            sent, notification_error = notify_submission_saved(
                task,
                submitter_name,
                submitter_email,
                "file bài làm",
                submission,
            )
            if not sent:
                print("Không gửi được email thông báo bài nộp file: %s" % notification_error)
    send_json(self, 200, {"ok": True, "saved": True})
