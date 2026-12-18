from urllib.parse import unquote
import secrets

from server6 import (
    GROUP_DATA_LOCK,
    ROSTER_UPLOAD_LIMIT,
    get_roster_upload_root,
    get_session_user,
    is_creator,
    read_group_data,
    remove_roster_file,
    roster_from_csv,
    roster_from_docx,
    roster_from_xlsx,
    send_json,
    store_roster_file,
    write_group_data,
)


def handle_post(self, path):
    if path == "/api/roster/import":
        user = get_session_user(self)
        if not user:
            send_json(self, 401, {"error": "Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Hãy đăng nhập lại."})
            return
        if not is_creator(user):
            send_json(self, 403, {"error": "Chỉ người quản lý được nhập danh sách lớp."})
            return
        try:
            roster_root = get_roster_upload_root(user)
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            send_json(self, 400, {"error": "Kích thước tệp không hợp lệ."})
            return
        if content_length <= 0 or content_length > ROSTER_UPLOAD_LIMIT:
            send_json(self, 413, {"error": "Tệp danh sách phải nhỏ hơn hoặc bằng 5 MB."})
            return
        file_name = unquote(self.headers.get("X-File-Name", "")).lower()
        file_bytes = self.rfile.read(content_length)
        try:
            if file_name.endswith(".xlsx"):
                imported_members = roster_from_xlsx(file_bytes)
            elif file_name.endswith(".docx"):
                imported_members = roster_from_docx(file_bytes)
            elif file_name.endswith(".csv"):
                imported_members = roster_from_csv(file_bytes)
            else:
                raise ValueError("Chỉ nhận tệp .xlsx, .docx hoặc .csv.")
        except (ValueError, IndexError) as error:
            send_json(self, 400, {"error": str(error)})
            return
        if not imported_members:
            send_json(self, 400, {"error": "Không tìm thấy dòng tên và email hợp lệ trong tệp."})
            return
        try:
            roster_file = store_roster_file(
                file_bytes,
                unquote(self.headers.get("X-File-Name", "")),
                roster_root,
            )
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        except OSError as error:
            print("Không thể lưu tệp danh sách lớp: %s" % error)
            send_json(self, 500, {"error": "Không lưu được tệp danh sách lớp trên máy chủ."})
            return
        try:
            with GROUP_DATA_LOCK:
                group_data = read_group_data()
                active_project_id = str(user.get("active_project_id") or group_data.get("active_project_id", "")).strip()
                by_email = {
                    str(member.get("email", "")).casefold(): member
                    for member in group_data["members"]
                    if isinstance(member, dict)
                    and member.get("email")
                    and str(member.get("projectId", active_project_id)) == active_project_id
                }
                for imported in imported_members:
                    existing = by_email.get(imported["email"])
                    if existing:
                        existing["projectId"] = active_project_id
                        previous_name = str(existing.get("name", ""))
                        existing["name"] = imported["name"]
                        if previous_name != imported["name"]:
                            for task in group_data["tasks"]:
                                if not isinstance(task, dict):
                                    continue
                                task_email = str(task.get("ownerEmail", "")).casefold()
                                task_owner = str(task.get("owner", "")).casefold()
                                if (
                                    task_email == imported["email"].casefold()
                                    or (not task_email and task_owner == previous_name.casefold())
                                ) and str(task.get("projectId", active_project_id)) == active_project_id:
                                    task["owner"] = imported["name"]
                    else:
                        imported["id"] = secrets.token_hex(8)
                        imported["projectId"] = active_project_id
                        group_data["members"].append(imported)
                group_data["revision"] += 1
                write_group_data(group_data)
        except (OSError, RuntimeError) as error:
            try:
                remove_roster_file(roster_file["stored_name"], roster_root)
            except (OSError, ValueError, FileNotFoundError, PermissionError) as cleanup_error:
                print("Không thể dọn tệp danh sách chưa nhập: %s" % cleanup_error)
            print("Không thể cập nhật danh sách thành viên: %s" % error)
            send_json(self, 500, {"error": "Không cập nhật được danh sách thành viên."})
            return
        send_json(self, 200, {
            "ok": True,
            "imported": len(imported_members),
            "revision": group_data["revision"],
            "members": [
                member for member in group_data["members"]
                if isinstance(member, dict)
                and str(member.get("projectId", active_project_id)) == active_project_id
            ],
            "tasks": [
                task for task in group_data["tasks"]
                if isinstance(task, dict)
                and str(task.get("projectId", active_project_id)) == active_project_id
            ],
            "evaluations": [
                evaluation for evaluation in group_data["evaluations"]
                if isinstance(evaluation, dict)
                and str(evaluation.get("projectId", active_project_id)) == active_project_id
            ],
            "file": roster_file,
        })
        return

