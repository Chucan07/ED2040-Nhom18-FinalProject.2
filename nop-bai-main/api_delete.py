from urllib.parse import parse_qs
from urllib.parse import urlsplit
import hmac

from server6 import (
    AUTH_LOCK,
    AUTH_SESSIONS,
    EMAIL_SCHEDULES_FILE,
    EMAIL_SCHEDULE_LOCK,
    GROUP_DATA_LOCK,
    SAFE_STORED_NAME,
    clear_roster_files,
    create_unique_group_pin,
    get_pending_marker,
    get_roster_upload_root,
    get_roster_upload_root_for_project,
    get_session_user,
    get_storage_directory,
    has_task_access,
    is_creator,
    read_email_schedules,
    read_group_data,
    remove_roster_file,
    remove_task_uploads,
    request_is_same_origin,
    send_json,
    write_group_data,
    write_json_file,
)


def handle_request(self):
    parsed_url = urlsplit(self.path)
    if parsed_url.path == "/api/projects":
        if not request_is_same_origin(self):
            send_json(self, 403, {"error": "Chỉ nhận yêu cầu từ trang web này."})
            return
        user = get_session_user(self)
        if not is_creator(user):
            send_json(self, 403, {"error": "Chỉ người quản lý được xóa dự án."})
            return
        query = parse_qs(parsed_url.query)
        project_id = str(query.get("project_id", [""])[0]).strip()
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
            projects = group_data.get("projects", [])
            project = next((
                item for item in projects
                if isinstance(item, dict)
                and item.get("id") == project_id
                and str(item.get("creator_email", "")).casefold() == str(user["email"]).casefold()
            ), None)
            if not project:
                send_json(self, 404, {"error": "Không tìm thấy dự án."})
                return
            owned_projects = [
                item for item in projects
                if isinstance(item, dict)
                and str(item.get("creator_email", "")).casefold() == str(user["email"]).casefold()
            ]
            is_last_project = len(owned_projects) == 1
            deleted_tasks = [
                task for task in group_data.get("tasks", [])
                if isinstance(task, dict)
                and str(task.get("projectId", project_id)) == project_id
            ]
            deleted_task_ids = {
                str(task.get("id", ""))
                for task in deleted_tasks
                if task.get("id")
            }
            other_project_task_ids = {
                str(task.get("id", ""))
                for task in group_data.get("tasks", [])
                if isinstance(task, dict)
                and str(task.get("projectId", project_id)) != project_id
            }
            if deleted_task_ids.intersection(other_project_task_ids):
                send_json(self, 409, {
                    "error": "Không thể dọn tệp vì mã công việc bị trùng giữa các dự án."
                })
                return
            try:
                roster_root = get_roster_upload_root_for_project(project_id, group_data)
                remove_task_uploads(deleted_tasks)
                clear_roster_files(roster_root)
            except (OSError, ValueError) as error:
                print("Không thể dọn toàn bộ dữ liệu dự án: %s" % error)
                send_json(self, 500, {
                    "error": "Không xóa được toàn bộ tệp của dự án. Dữ liệu chưa được làm sạch."
                })
                return
            if is_last_project:
                project["name"] = "Dự án chính"
                project["pin"] = create_unique_group_pin(group_data)
                group_data["members"] = [
                    member for member in group_data.get("members", [])
                    if not (
                        isinstance(member, dict)
                        and str(member.get("projectId", project_id)) == project_id
                    )
                ]
                group_data["join_pin"] = (
                    project["pin"]
                    if str(group_data.get("active_project_id", "")) == project_id
                    else group_data.get("join_pin", "")
                )
            else:
                group_data["projects"] = [
                    item for item in projects
                    if not (isinstance(item, dict) and item.get("id") == project_id)
                ]
                group_data["members"] = [
                    member for member in group_data.get("members", [])
                    if not (
                        isinstance(member, dict)
                        and str(member.get("projectId", project_id)) == project_id
                    )
                ]
            group_data["tasks"] = [
                task for task in group_data.get("tasks", [])
                if not (
                    isinstance(task, dict)
                    and str(task.get("projectId", project_id)) == project_id
                )
            ]
            group_data["evaluations"] = [
                evaluation for evaluation in group_data.get("evaluations", [])
                if not (
                    isinstance(evaluation, dict)
                    and str(evaluation.get("projectId", project_id)) == project_id
                )
            ]
            if not is_last_project and str(group_data.get("active_project_id", "")) == project_id:
                remaining = next((
                    item for item in group_data["projects"]
                    if isinstance(item, dict)
                    and str(item.get("creator_email", "")).casefold() == str(user["email"]).casefold()
                ), None)
                group_data["active_project_id"] = remaining["id"] if remaining else ""
            group_data["revision"] = int(group_data.get("revision", 0)) + 1
            write_group_data(group_data)
            cookie_header = self.headers.get("Cookie", "")
            active_project_id = (
                str(user.get("active_project_id") or project_id).strip()
                if is_last_project
                else str(group_data.get("active_project_id", "")).strip()
            )
            if not is_last_project:
                with AUTH_LOCK:
                    for session_token, session in AUTH_SESSIONS.items():
                        for part in cookie_header.split(";"):
                            key, separator, value = part.strip().partition("=")
                            if separator and key == "group_session" and hmac.compare_digest(value, session_token):
                                session["active_project_id"] = active_project_id
                                break
        try:
            with EMAIL_SCHEDULE_LOCK:
                schedules = read_email_schedules()
                write_json_file(
                    EMAIL_SCHEDULES_FILE,
                    [
                        schedule for schedule in schedules
                        if not (
                            isinstance(schedule, dict)
                            and (
                                str(schedule.get("project_id", "")) == project_id
                                or (
                                    not schedule.get("project_id")
                                    and str(schedule.get("id", "")) in deleted_task_ids
                                )
                            )
                        )
                    ],
                )
        except OSError as error:
            print("Không thể xóa lịch nhắc của dự án: %s" % error)
            send_json(self, 500, {
                "error": "Dữ liệu dự án đã được xóa nhưng không dọn được toàn bộ lịch nhắc."
            })
            return
        send_json(self, 200, {
            "ok": True,
            "active_project_id": active_project_id,
            "reset": is_last_project,
            **({"pin": str(project.get("pin", ""))} if is_last_project else {}),
        })
        return

    if parsed_url.path == "/api/roster/file":
        if not request_is_same_origin(self):
            send_json(self, 403, {"error": "Chỉ nhận yêu cầu từ trang web này."})
            return
        user = get_session_user(self)
        if not is_creator(user):
            send_json(self, 403, {"error": "Chỉ người quản lý được xóa tệp danh sách lớp."})
            return
        stored_name = parse_qs(parsed_url.query).get("file", [""])[0]
        try:
            remove_roster_file(stored_name, get_roster_upload_root(user))
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        except FileNotFoundError as error:
            send_json(self, 404, {"error": str(error)})
            return
        except PermissionError as error:
            send_json(self, 409, {"error": str(error)})
            return
        except OSError as error:
            print("Không thể xóa tệp danh sách lớp: %s" % error)
            send_json(self, 500, {"error": "Không xóa được tệp danh sách lớp."})
            return
        send_json(self, 200, {"ok": True})
        return

    if parsed_url.path != "/api/submission":
        send_json(self, 404, {"error": "Không tìm thấy chức năng xóa bài nộp."})
        return
    user = get_session_user(self)

    query = parse_qs(parsed_url.query)
    task_id = query.get("task_id", [""])[0]
    owner = query.get("owner", [""])[0]
    stored_name = query.get("file", [""])[0]
    if not has_task_access(self, user, task_id, owner):
        send_json(self, 403, {"error": "Bạn chỉ được xóa bài nộp của mình."})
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
        send_json(self, 400, {"error": "Không thể xóa đường dẫn file không hợp lệ."})
        return
    resolved_path = file_path.resolve()
    if not resolved_path.is_relative_to(directory) or not resolved_path.is_file():
        send_json(self, 404, {"error": "Không tìm thấy file bài nộp."})
        return
    pending_marker = get_pending_marker(directory, stored_name)
    if pending_marker.is_symlink() or not pending_marker.is_file():
        send_json(self, 409, {"error": "File đã được lưu cố định và không thể xóa."})
        return
    try:
        resolved_path.unlink()
        pending_marker.unlink()
    except OSError as error:
        print("Không thể xóa file bài nộp: %s" % error)
        send_json(self, 500, {"error": "Không xóa được file bài nộp."})
        return
    send_json(self, 200, {"ok": True})
