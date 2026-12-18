from datetime import datetime
import hmac
import secrets

from server6 import (
    AUTH_LOCK,
    AUTH_SESSIONS,
    GROUP_DATA_LOCK,
    create_unique_group_pin,
    get_session_user,
    is_creator,
    read_group_data,
    read_request_json,
    send_json,
    write_group_data,
)


def handle_post(self, path):
    if path in ("/api/projects", "/api/projects/select"):
        user = get_session_user(self)
        if not is_creator(user):
            send_json(self, 403, {"error": "Chỉ người quản lý được quản lý dự án."})
            return
        try:
            payload = read_request_json(self, 16 * 1024)
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
            projects = [
                project for project in group_data.get("projects", [])
                if isinstance(project, dict)
                and str(project.get("creator_email", "")).casefold() == str(user["email"]).casefold()
            ]
            if path == "/api/projects/select":
                project_id = str(payload.get("project_id", "")).strip()
                selected = next((project for project in projects if project.get("id") == project_id), None)
                if not selected:
                    send_json(self, 404, {"error": "Không tìm thấy dự án."})
                    return
                group_data["active_project_id"] = project_id
                write_group_data(group_data)
                cookie_header = self.headers.get("Cookie", "")
                with AUTH_LOCK:
                    for session_token, session in AUTH_SESSIONS.items():
                        for part in cookie_header.split(";"):
                            key, separator, value = part.strip().partition("=")
                            if separator and key == "group_session" and hmac.compare_digest(value, session_token):
                                session["active_project_id"] = project_id
                                break
                send_json(self, 200, {
                    "ok": True,
                    "active_project_id": project_id,
                    "pin": str(selected.get("pin", "")).strip(),
                })
                return

            name = " ".join(str(payload.get("name", "")).split())[:120]
            if not name:
                send_json(self, 400, {"error": "Nhập tên dự án."})
                return
            existing_project_ids = {
                str(project.get("id", ""))
                for project in group_data.get("projects", [])
                if isinstance(project, dict)
            }
            project_id = "project-" + secrets.token_hex(8)
            while project_id in existing_project_ids:
                project_id = "project-" + secrets.token_hex(8)
            pin = create_unique_group_pin(group_data)
            projects.append({
                "id": project_id,
                "name": name,
                "pin": pin,
                "creator_email": str(user["email"]).lower(),
                "creator_name": str(user.get("name", "")),
                "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            })
            all_projects = [
                project for project in group_data.get("projects", [])
                if isinstance(project, dict)
            ]
            all_projects.extend([project for project in projects if project not in all_projects])
            group_data["projects"] = all_projects
            group_data["active_project_id"] = project_id
            write_group_data(group_data)
            cookie_header = self.headers.get("Cookie", "")
            with AUTH_LOCK:
                for session_token, session in AUTH_SESSIONS.items():
                    for part in cookie_header.split(";"):
                        key, separator, value = part.strip().partition("=")
                        if separator and key == "group_session" and hmac.compare_digest(value, session_token):
                            session["active_project_id"] = project_id
                            break
        send_json(self, 200, {
            "ok": True,
            "project": {
                "id": project_id,
                "name": name,
                "pin": pin,
                "creator_email": str(user["email"]).lower(),
            },
        })
        return

