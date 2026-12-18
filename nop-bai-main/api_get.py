from urllib.parse import parse_qs
from urllib.parse import quote
from urllib.parse import unquote
from urllib.parse import urlsplit
import shutil

from server6 import (
    GROUP_DATA_LOCK,
    PUBLIC_BASE_URL,
    ROOT,
    SAFE_STORED_NAME,
    create_group_pin,
    email_is_configured,
    get_email_provider,
    get_project_creator_name,
    get_roster_file_path,
    get_roster_files,
    get_roster_upload_root,
    get_session_user,
    get_shared_assignment,
    get_storage_directory,
    get_submissions,
    has_task_access,
    is_creator,
    parse_deadline,
    read_group_data,
    send_json,
    write_group_data,
)


def handle_request(self):
    parsed_url = urlsplit(self.path)
    if parsed_url.path == "/api/health":
        send_json(self, 200, {"ok": True})
        return

    if parsed_url.path == "/api/notifications/config":
        send_json(self, 200, {
            "enabled": email_is_configured(),
            "provider": get_email_provider(),
            "public_base_url": PUBLIC_BASE_URL,
        })
        return

    if parsed_url.path == "/api/projects":
        user = get_session_user(self)
        if not is_creator(user):
            send_json(self, 403, {"error": "Chỉ người quản lý được quản lý dự án."})
            return
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
        active_project_id = str(user.get("active_project_id") or group_data.get("active_project_id", "")).strip()
        projects = [
            {
                "id": str(project["id"]),
                "name": str(project.get("name", "Dự án")),
                "pin": str(project.get("pin", project.get("join_pin", ""))),
                "creator_email": str(project.get("creator_email", "")),
            }
            for project in group_data.get("projects", [])
            if isinstance(project, dict)
            and str(project.get("creator_email", "")).casefold() == str(user["email"]).casefold()
        ]
        send_json(self, 200, {
            "projects": projects,
            "active_project_id": active_project_id,
        })
        return

    if parsed_url.path == "/api/projects/available":
        query = parse_qs(parsed_url.query)
        email = str(query.get("email", [""])[0]).strip().lower()
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
        projects = [
            {
                "id": str(project["id"]),
                "name": str(project.get("name", "Dự án")),
            }
            for project in group_data.get("projects", [])
            if isinstance(project, dict)
            and str(project.get("creator_email", "")).casefold() == email
        ]
        send_json(self, 200, {"projects": projects})
        return

    if parsed_url.path == "/api/auth/status":
        user = get_session_user(self)
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
            active_project_id = str(
                user.get("active_project_id") or group_data.get("active_project_id", "")
            ).strip() if user else str(group_data.get("active_project_id", "")).strip()
            active_project = next((
                project for project in group_data.get("projects", [])
                if isinstance(project, dict) and str(project.get("id", "")) == active_project_id
            ), None)
            active_project_pin = str(
                active_project.get("pin", group_data.get("join_pin", ""))
                if active_project else group_data.get("join_pin", "")
            ).strip()
            if is_creator(user) and not group_data.get("join_pin"):
                group_data["join_pin"] = create_group_pin()
                write_group_data(group_data)
                active_project_pin = group_data["join_pin"]
        send_json(self, 200, {
            "authenticated": bool(user),
            "user": {
                "name": user["name"],
                "email": user["email"],
                "role": user["role"],
                "is_primary_creator": user["is_primary_creator"],
                "group_pin_access": bool(user.get("group_pin_access")),
                "active_project_id": active_project_id,
                "join_pin": active_project_pin,
            } if user else None,
            "has_primary_creator": bool(group_data.get("primary_creator_email")),
            "active_project_id": active_project_id,
        })
        return

    if parsed_url.path == "/api/assignment":
        query = parse_qs(parsed_url.query)
        task_id = query.get("task_id", [""])[0]
        assignment = get_shared_assignment(self, task_id)
        if not assignment:
            send_json(self, 404, {"error": "Liên kết công việc không hợp lệ hoặc đã bị thu hồi."})
            return
        task, evaluations = assignment
        public_task = dict(task)
        public_task.pop("shareToken", None)
        send_json(self, 200, {
            "task": public_task,
            "evaluations": evaluations,
        })
        return

    if parsed_url.path == "/api/group/data":
        user = get_session_user(self)
        if not is_creator(user) and not (user and user.get("group_pin_access")):
            send_json(self, 403, {"error": "Chỉ người quản lý được xem bảng quản lý nhóm."})
            return
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
        if is_creator(user):
            active_project_id = str(user.get("active_project_id") or group_data.get("active_project_id", "")).strip()
            creator_email = str(user.get("email", "")).casefold()
            owned_projects = [
                project for project in group_data.get("projects", [])
                if isinstance(project, dict)
                and (
                    str(project.get("creator_email", "")).casefold() == creator_email
                    or (
                        user.get("is_primary_creator")
                        and str(project.get("id", "")) == active_project_id
                        and not str(project.get("creator_email", "")).strip()
                    )
                )
            ]
            group_data["projects"] = owned_projects
            selected_project = next((
                project for project in owned_projects
                if str(project.get("id", "")) == active_project_id
            ), None)
            group_data["active_project_id"] = active_project_id
            group_data["join_pin"] = (
                str(selected_project.get("pin", "")).strip()
                if selected_project else ""
            )
            if not user.get("is_primary_creator"):
                group_data["creator_emails"] = []
                group_data["primary_creator_email"] = ""
            group_data["members"] = [
                member for member in group_data.get("members", [])
                if isinstance(member, dict)
                and str(member.get("projectId", active_project_id)) == active_project_id
            ]
            group_data["tasks"] = [
                task for task in group_data.get("tasks", [])
                if isinstance(task, dict)
                and str(task.get("projectId", active_project_id)) == active_project_id
            ]
            task_ids = {task.get("id") for task in group_data["tasks"]}
            group_data["evaluations"] = [
                evaluation for evaluation in group_data.get("evaluations", [])
                if isinstance(evaluation, dict)
                and str(evaluation.get("projectId", active_project_id)) == active_project_id
            ]
        revision = group_data.get("revision", 0)
        is_empty = (
            not group_data["tasks"]
            and not group_data["members"]
            and not group_data.get("evaluations", [])
        )
        if is_creator(user):
            group_data.pop("creator_requests", None)
        elif user.get("group_pin_access"):
            active_project_id = str(user.get("active_project_id") or "").strip()
            group_data["projects"] = [
                project for project in group_data.get("projects", [])
                if isinstance(project, dict)
                and str(project.get("id", "")) == active_project_id
            ]
            group_data["active_project_id"] = active_project_id
            group_data["members"] = [
                member for member in group_data.get("members", [])
                if isinstance(member, dict)
                and str(member.get("projectId", active_project_id)) == active_project_id
            ]
            group_data["tasks"] = [
                task for task in group_data.get("tasks", [])
                if isinstance(task, dict)
                and str(task.get("projectId", active_project_id)) == active_project_id
            ]
            group_data["evaluations"] = [
                evaluation for evaluation in group_data.get("evaluations", [])
                if isinstance(evaluation, dict)
                and str(evaluation.get("projectId", active_project_id)) == active_project_id
            ]
            responsible = next((
                member for member in group_data["members"]
                if isinstance(member, dict)
                and str(member.get("email", "")).casefold()
                == str(group_data.get("primary_creator_email", "")).casefold()
            ), None)
            active_project = next((
                project for project in group_data.get("projects", [])
                if isinstance(project, dict)
                and str(project.get("id", "")) == active_project_id
            ), None)
            if active_project:
                responsible_name = get_project_creator_name(
                    active_project,
                    group_data["members"],
                    responsible.get("name", "") if responsible else "",
                )
            else:
                responsible_name = (
                    str(responsible.get("name", ""))
                    if responsible else "Người quản lý"
                )
            group_data["projects"] = [{
                "id": str(active_project.get("id", "")),
                "name": str(active_project.get("name", "Dự án")),
            }] if active_project else []
            group_data.pop("creator_requests", None)
            group_data.pop("join_pin", None)
            group_data["creator_emails"] = []
            group_data["primary_creator_email"] = ""
            for member in group_data["members"]:
                if isinstance(member, dict):
                    member.pop("joined_revision", None)
                    member.pop("email", None)
            for task in group_data["tasks"]:
                if isinstance(task, dict):
                    task.pop("shareToken", None)
                    if str(task.get("ownerEmail", "")).casefold() != str(user["email"]).casefold():
                        task.pop("ownerEmail", None)
        else:
            member_names = {
                str(member.get("name", "")).casefold()
                for member in group_data["members"]
                if isinstance(member, dict)
                and str(member.get("email", "")).casefold() == user["email"]
            }
            group_data["tasks"] = [
                task for task in group_data["tasks"]
                if isinstance(task, dict)
                and (
                    str(task.get("ownerEmail", "")).casefold() == user["email"]
                    or (
                        not task.get("ownerEmail")
                        and str(task.get("owner", "")).casefold() in member_names
                    )
                )
            ]
            task_ids = {task.get("id") for task in group_data["tasks"]}
            group_data["members"] = [
                member for member in group_data["members"]
                if isinstance(member, dict) and member.get("email", "").casefold() == user["email"]
            ]
            group_data["evaluations"] = [
                evaluation for evaluation in group_data["evaluations"]
                if isinstance(evaluation, dict) and evaluation.get("taskId") in task_ids
            ]
            group_data["creator_emails"] = []
            group_data["primary_creator_email"] = ""
        send_json(self, 200, {
            "data": group_data,
            "revision": revision,
            "is_empty": is_empty,
            **({"responsible_name": responsible_name} if user.get("group_pin_access") else {}),
            "user": {
                "name": user["name"],
                "email": user["email"],
                "role": user["role"],
                "is_primary_creator": user["is_primary_creator"],
            },
        })
        return

    if parsed_url.path == "/api/creators/requests":
        user = get_session_user(self)
        send_json(self, 403, {"error": "Hệ thống không hỗ trợ người quản lý thứ hai."})
        return

    if parsed_url.path == "/api/roster/files":
        user = get_session_user(self)
        if not is_creator(user):
            send_json(self, 403, {"error": "Chỉ người quản lý được xem tệp danh sách lớp."})
            return
        try:
            roster_root = get_roster_upload_root(user)
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        send_json(self, 200, {"files": get_roster_files(roster_root)})
        return

    if parsed_url.path == "/api/roster/file":
        user = get_session_user(self)
        if not is_creator(user):
            send_json(self, 403, {"error": "Chỉ người quản lý được tải tệp danh sách lớp."})
            return
        stored_name = parse_qs(parsed_url.query).get("file", [""])[0]
        try:
            roster_root = get_roster_upload_root(user)
            file_path = get_roster_file_path(stored_name, roster_root)
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        except FileNotFoundError as error:
            send_json(self, 404, {"error": str(error)})
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header(
            "Content-Disposition",
            "attachment; filename*=UTF-8''" + quote(
                unquote(stored_name.split("-", 2)[-1]),
                safe="",
            ),
        )
        self.send_header("Content-Length", str(file_path.stat().st_size))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        with file_path.open("rb") as file_stream:
            shutil.copyfileobj(file_stream, self.wfile)
        return

    if parsed_url.path == "/api/submissions":
        user = get_session_user(self)
        query = parse_qs(parsed_url.query)
        task_id = query.get("task_id", [""])[0]
        owner = query.get("owner", [""])[0]
        if not has_task_access(self, user, task_id, owner):
            send_json(self, 403, {"error": "Bạn chỉ được xem bài nộp của mình."})
            return
        deadline = query.get("deadline", [""])[0]
        deadline_time = query.get("deadline_time", [""])[0]
        assignment = get_shared_assignment(self, task_id)
        if assignment:
            deadline = str(assignment[0].get("deadline", ""))
            deadline_time = str(assignment[0].get("deadlineTime") or "23:59")
        try:
            parse_deadline(deadline, deadline_time)
            directory = get_storage_directory(task_id, owner)
            files = (
                get_submissions(directory, deadline, deadline_time)
                if directory.exists()
                else []
            )
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        send_json(self, 200, {"files": files})
        return

    if parsed_url.path == "/api/file":
        user = get_session_user(self)
        query = parse_qs(parsed_url.query)
        task_id = query.get("task_id", [""])[0]
        owner = query.get("owner", [""])[0]
        stored_name = query.get("file", [""])[0]
        if not has_task_access(self, user, task_id, owner):
            send_json(self, 403, {"error": "Bạn chỉ được tải bài nộp của mình."})
            return
        try:
            directory = get_storage_directory(task_id, owner)
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        if not SAFE_STORED_NAME.fullmatch(stored_name):
            send_json(self, 400, {"error": "Tên file không hợp lệ."})
            return
        file_path = (directory / stored_name).resolve()
        if not file_path.is_relative_to(directory) or not file_path.is_file():
            send_json(self, 404, {"error": "Không tìm thấy file."})
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header(
            "Content-Disposition",
            "attachment; filename*=UTF-8''" + quote(
                unquote(stored_name.split("-", 2)[-1]),
                safe="",
            ),
        )
        self.send_header("Content-Length", str(file_path.stat().st_size))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        with file_path.open("rb") as file_stream:
            shutil.copyfileobj(file_stream, self.wfile)
        return

    static_files = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/index.html": ("index.html", "text/html; charset=utf-8"),
        "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json; charset=utf-8"),
    }
    if parsed_url.path in static_files:
        file_name, content_type = static_files[parsed_url.path]
        page_path = ROOT / file_name
        body = page_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)
        return

    send_json(self, 404, {"error": "Không tìm thấy trang."})
