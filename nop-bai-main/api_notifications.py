from datetime import datetime
import json

from server6 import (
    EMAIL_PATTERN,
    EMAIL_SCHEDULES_FILE,
    EMAIL_SCHEDULE_LOCK,
    GROUP_DATA_LOCK,
    MAX_NOTIFICATION_BODY_LENGTH,
    MAX_NOTIFICATION_TITLE_LENGTH,
    SAFE_ID,
    allow_email_send,
    email_is_configured,
    get_session_user,
    get_shared_assignment,
    is_creator,
    read_email_schedules,
    read_group_data,
    request_is_same_origin,
    send_email,
    send_json,
    user_can_access_task,
    write_json_file,
)


def handle_post(self, path):
    notification_paths = ("/api/notifications/send", "/api/notifications/schedules")
    if path in notification_paths:
        if not request_is_same_origin(self):
            send_json(self, 403, {"error": "Chỉ nhận yêu cầu gửi email từ trang web này."})
            return
        user = get_session_user(self)
        if not user:
            if path != "/api/notifications/send" or not self.headers.get("X-Assignment-Token"):
                send_json(self, 401, {"error": "Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Hãy đăng nhập lại."})
                return
        if not email_is_configured():
            send_json(self, 503, {"error": "Máy chủ chưa cấu hình SMTP để gửi email."})
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            send_json(self, 400, {"error": "Kích thước dữ liệu không hợp lệ."})
            return
        if content_length <= 0 or content_length > 256 * 1024:
            send_json(self, 413, {"error": "Dữ liệu thông báo vượt quá giới hạn."})
            return
        try:
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            send_json(self, 400, {"error": "Dữ liệu JSON không hợp lệ."})
            return
        if not isinstance(payload, dict):
            send_json(self, 400, {"error": "Dữ liệu email phải là một đối tượng JSON."})
            return

        if path == "/api/notifications/send":
            email = str(payload.get("email", "")).strip().lower()
            title = str(payload.get("title", "")).strip()
            body = str(payload.get("body", "")).strip()
            task_id = str(payload.get("task_id", ""))
            if (
                not EMAIL_PATTERN.fullmatch(email)
                or not SAFE_ID.fullmatch(task_id)
                or not title
                or not body
                or "\r" in title
                or "\n" in title
                or len(title) > MAX_NOTIFICATION_TITLE_LENGTH
                or len(body) > MAX_NOTIFICATION_BODY_LENGTH
            ):
                send_json(self, 400, {"error": "Email hoặc nội dung thông báo không hợp lệ."})
                return
            with GROUP_DATA_LOCK:
                group_data = read_group_data()
                active_project_id = str(user.get("active_project_id", "")).strip() if user else ""
                task = next((
                    item for item in group_data.get("tasks", [])
                    if isinstance(item, dict)
                    and item.get("id") == task_id
                    and (
                        not is_creator(user)
                        or str(item.get("projectId", active_project_id)) == active_project_id
                    )
                ), None)
            if not task:
                send_json(self, 404, {"error": "Không tìm thấy công việc để gửi thông báo."})
                return
            owner_email = str(task.get("ownerEmail", "")).strip().lower()
            if not owner_email:
                with GROUP_DATA_LOCK:
                    owner_member = next((
                        item for item in read_group_data().get("members", [])
                        if isinstance(item, dict)
                        and str(item.get("projectId", task.get("projectId", "")))
                        == str(task.get("projectId", ""))
                        and str(item.get("name", "")).casefold() == str(task.get("owner", "")).casefold()
                    ), None)
                owner_email = str(owner_member.get("email", "")).strip().lower() if owner_member else ""
            with GROUP_DATA_LOCK:
                owner_member = next((
                    item for item in read_group_data().get("members", [])
                    if isinstance(item, dict)
                    and str(item.get("projectId", task.get("projectId", "")))
                    == str(task.get("projectId", ""))
                    and str(item.get("name", "")).casefold() == str(task.get("owner", "")).casefold()
                ), None)
            member_email = str(owner_member.get("email", "")).strip().lower() if owner_member else ""
            if email not in (owner_email, member_email):
                send_json(self, 403, {"error": "Chỉ được gửi email cho người quản lý hoặc người nộp của công việc."})
                return
            if not is_creator(user):
                if user:
                    authorized = user_can_access_task(user, task_id, str(task.get("owner", "")))
                else:
                    assignment = get_shared_assignment(self, task_id)
                    authorized = bool(assignment and assignment[0].get("id") == task_id)
                if not authorized:
                    send_json(self, 403, {"error": "Bạn không có quyền gửi thông báo cho công việc này."})
                    return
            if not allow_email_send(self.client_address[0], email):
                send_json(self, 429, {
                    "error": "Đã gửi quá nhiều email gần đây. Vui lòng thử lại sau."
                })
                return
            try:
                send_email(
                    email,
                    title,
                    body,
                    project_id=task.get("projectId"),
                )
            except RuntimeError as error:
                send_json(self, 502, {"error": str(error)})
                return
            send_json(self, 200, {"ok": True, "email_sent": True})
            return

        if not is_creator(user):
            send_json(self, 403, {"error": "Chỉ người quản lý được đồng bộ lịch email."})
            return
        schedules = payload.get("schedules")
        if not isinstance(schedules, list) or len(schedules) > 1000:
            send_json(self, 400, {"error": "Danh sách lịch nhắc không hợp lệ."})
            return
        clean_schedules = []
        active_project_id = str(user.get("active_project_id", "")).strip()
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
            project_tasks = {
                str(task.get("id", "")): task
                for task in group_data.get("tasks", [])
                if isinstance(task, dict)
                and str(task.get("projectId", active_project_id)) == active_project_id
            }
            project_members = [
                member for member in group_data.get("members", [])
                if isinstance(member, dict)
                and str(member.get("projectId", active_project_id)) == active_project_id
            ]
        for schedule in schedules:
            if not isinstance(schedule, dict):
                send_json(self, 400, {"error": "Một lịch nhắc không hợp lệ."})
                return
            task_id = str(schedule.get("id", ""))
            email = str(schedule.get("email", "")).strip().lower()
            try:
                deadline_text = str(schedule.get("deadline_at", ""))
                if deadline_text.endswith("Z"):
                    deadline_text = deadline_text[:-1] + "+00:00"
                deadline_at = datetime.fromisoformat(deadline_text)
            except ValueError:
                send_json(self, 400, {"error": "Thời hạn trong lịch nhắc không hợp lệ."})
                return
            if (
                not SAFE_ID.fullmatch(task_id)
                or not EMAIL_PATTERN.fullmatch(email)
                or deadline_at.tzinfo is None
                or len(str(schedule.get("task_name", ""))) > 120
                or len(str(schedule.get("owner", ""))) > 80
            ):
                send_json(self, 400, {"error": "Thông tin người nhận/lịch nhắc không hợp lệ."})
                return
            task = project_tasks.get(task_id)
            if not task:
                send_json(self, 404, {
                    "error": "Lịch nhắc chứa công việc không thuộc dự án hiện tại."
                })
                return
            task_owner_email = str(task.get("ownerEmail", "")).strip().lower()
            if not task_owner_email:
                owner_member = next((
                    member for member in project_members
                    if str(member.get("name", "")).casefold()
                    == str(task.get("owner", "")).casefold()
                ), None)
                task_owner_email = (
                    str(owner_member.get("email", "")).strip().lower()
                    if owner_member else ""
                )
            if email != task_owner_email:
                send_json(self, 403, {
                    "error": "Email nhắc bài phải thuộc người phụ trách công việc."
                })
                return
            clean_schedules.append({
                "id": task_id,
                "email": email,
                "task_name": str(task.get("name", schedule.get("task_name", "Công việc"))),
                "owner": str(task.get("owner", schedule.get("owner", "Thành viên"))),
                "deadline_at": deadline_at.isoformat(),
                "project_id": active_project_id,
                "completed": schedule.get("completed") is True
                or schedule.get("has_on_time_submission") is True,
            })
        with EMAIL_SCHEDULE_LOCK:
            previous = read_email_schedules()
            for item in previous:
                if (
                    isinstance(item, dict)
                    and not item.get("project_id")
                    and str(item.get("id", "")) in project_tasks
                ):
                    item["project_id"] = active_project_id
            previous_by_key = {
                (str(item.get("project_id", "")), item.get("id"), item.get("deadline_at")): item
                for item in previous
                if isinstance(item, dict)
            }
            for schedule in clean_schedules:
                previous_item = previous_by_key.get((
                    active_project_id,
                    schedule["id"],
                    schedule["deadline_at"],
                ))
                schedule["sent"] = previous_item.get("sent", []) if previous_item else []
            other_project_schedules = [
                item for item in previous
                if isinstance(item, dict)
                and str(item.get("project_id", "")) != active_project_id
            ]
            write_json_file(
                EMAIL_SCHEDULES_FILE,
                other_project_schedules + clean_schedules,
            )
        send_json(self, 200, {"ok": True, "schedules": len(clean_schedules)})
        return

