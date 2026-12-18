from datetime import datetime
import hmac
import json
import re
import secrets
import time

from server6 import (
    AUTH_CODES,
    AUTH_CODE_MAX_ATTEMPTS,
    AUTH_CODE_TTL_SECONDS,
    AUTH_LOCK,
    AUTH_SESSIONS,
    AUTH_SESSION_TTL_SECONDS,
    EMAIL_PATTERN,
    GROUP_DATA_LOCK,
    GROUP_PIN_CHALLENGES,
    allow_email_send,
    allow_group_pin_attempt,
    clear_group_pin_attempts,
    create_group_pin,
    create_unique_group_pin,
    email_is_configured,
    format_verification_email,
    get_project_creator_name,
    get_session_user,
    is_creator,
    is_loopback_request,
    read_group_data,
    read_request_json,
    send_email,
    send_json,
    write_group_data,
)


def handle_post(self, path):
    if path == "/api/auth/join":
        try:
            payload = read_request_json(self, 16 * 1024)
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        client_ip = self.client_address[0]
        challenge_token = str(payload.get("ticket", "")).strip()
        if not challenge_token:
            pin = str(payload.get("pin", "")).strip()
            if not allow_group_pin_attempt(client_ip):
                send_json(self, 429, {
                    "error": "Đã thử quá nhiều lần. Hãy đợi 10 phút rồi thử lại."
                })
                return
            with GROUP_DATA_LOCK:
                group_data = read_group_data()
                matching_project = next((
                    project for project in group_data.get("projects", [])
                    if isinstance(project, dict)
                    and str(project.get("pin", "")).strip() == pin
                ), None)
                saved_pin = str(matching_project.get("pin", "")).strip() if matching_project else ""
                project_id = str(matching_project.get("id", "")).strip() if matching_project else ""
            if (
                not re.fullmatch(r"[0-9]{6}", pin)
                or not saved_pin
                or not project_id
            ):
                send_json(self, 401, {"error": "Mã PIN nhóm không đúng."})
                return
            challenge_token = secrets.token_urlsafe(32)
            with AUTH_LOCK:
                expired_challenges = [
                    key for key, value in GROUP_PIN_CHALLENGES.items()
                    if value["created_at"] + AUTH_CODE_TTL_SECONDS < time.time()
                ]
                for key in expired_challenges:
                    del GROUP_PIN_CHALLENGES[key]
                GROUP_PIN_CHALLENGES[challenge_token] = {
                    "pin": saved_pin,
                    "project_id": project_id,
                    "ip": client_ip,
                    "created_at": time.time(),
                    "attempts": 0,
                }
            send_json(self, 200, {"ok": True, "ticket": challenge_token})
            return

        with AUTH_LOCK:
            challenge = GROUP_PIN_CHALLENGES.get(challenge_token)
        if (
            not challenge
            or challenge["ip"] != client_ip
            or challenge["created_at"] + AUTH_CODE_TTL_SECONDS < time.time()
        ):
            with AUTH_LOCK:
                GROUP_PIN_CHALLENGES.pop(challenge_token, None)
            send_json(self, 401, {
                "error": "Phiên nhập PIN đã hết hạn. Hãy nhập lại mã PIN nhóm."
            })
            return
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
            active_project_id = str(challenge["project_id"]).strip()
            project = next((
                item for item in group_data.get("projects", [])
                if isinstance(item, dict)
                and str(item.get("id", "")) == active_project_id
                and hmac.compare_digest(str(item.get("pin", "")), challenge["pin"])
            ), None)
            if not project:
                with AUTH_LOCK:
                    GROUP_PIN_CHALLENGES.pop(challenge_token, None)
                send_json(self, 401, {"error": "PIN hoặc dự án không còn tồn tại."})
                return
            if not hmac.compare_digest(
                challenge["pin"],
                str(project.get("pin", "")),
            ):
                with AUTH_LOCK:
                    GROUP_PIN_CHALLENGES.pop(challenge_token, None)
                send_json(self, 401, {
                    "error": "PIN nhóm vừa được đổi. Hãy nhập mã mới."
                })
                return
            email = str(payload.get("email", "")).strip().lower()
            if not EMAIL_PATTERN.fullmatch(email):
                send_json(self, 400, {"error": "Nhập email hợp lệ."})
                return
            member = next((
                item for item in group_data["members"]
                if isinstance(item, dict)
                and str(item.get("projectId", active_project_id)) == active_project_id
                and str(item.get("email", "")).casefold() == email
            ), None)
            if not member:
                with AUTH_LOCK:
                    challenge["attempts"] += 1
                    if challenge["attempts"] >= AUTH_CODE_MAX_ATTEMPTS:
                        GROUP_PIN_CHALLENGES.pop(challenge_token, None)
                send_json(self, 403, {
                    "error": (
                        "Email chưa có trong danh sách thành viên. Hãy kiểm tra email hoặc nhờ người quản lý thêm."
                        if challenge["attempts"] < AUTH_CODE_MAX_ATTEMPTS
                        else "Email sai quá nhiều lần. Hãy nhập lại PIN nhóm."
                    ),
                    "retry_pin": challenge["attempts"] >= AUTH_CODE_MAX_ATTEMPTS,
                })
                return
            name = str(member["name"])
        with AUTH_LOCK:
            GROUP_PIN_CHALLENGES.pop(challenge_token, None)
        token = secrets.token_urlsafe(32)
        with AUTH_LOCK:
            AUTH_SESSIONS[token] = {
                "name": name,
                "email": email,
                "role": "group_pin_member",
                "join_pin": challenge["pin"],
                "active_project_id": active_project_id,
                "is_primary_creator": False,
                "expires_at": time.time() + AUTH_SESSION_TTL_SECONDS,
            }
        clear_group_pin_attempts(client_ip)
        secure_cookie = "; Secure" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else ""
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Set-Cookie",
            "group_session=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%s%s"
            % (token, AUTH_SESSION_TTL_SECONDS, secure_cookie),
        )
        body = json.dumps({
            "ok": True,
            "user": {
                "name": name,
                "email": email,
                "role": "member",
                "group_pin_access": True,
                "is_primary_creator": False,
                "active_project_id": active_project_id,
                "join_pin": challenge["pin"],
            },
        }, ensure_ascii=False).encode("utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return
    if path == "/api/auth/change-pin":
        user = get_session_user(self)
        if not is_creator(user):
            send_json(self, 403, {"error": "Chỉ người quản lý được đổi mã PIN nhóm."})
            return
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
            active_project_id = str(user.get("active_project_id") or group_data.get("active_project_id", "")).strip()
            project = next((
                item for item in group_data.get("projects", [])
                if isinstance(item, dict) and str(item.get("id", "")) == active_project_id
            ), None)
            if not project:
                send_json(self, 404, {"error": "Không tìm thấy dự án hiện tại."})
                return
            pin = create_group_pin(str(project.get("pin", "")))
            project["pin"] = pin
            group_data["join_pin"] = pin
            write_group_data(group_data)
        send_json(self, 200, {"ok": True, "join_pin": pin})
        return
    if path == "/api/auth/request-code":
        try:
            payload = read_request_json(self, 16 * 1024)
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        name = " ".join(str(payload.get("name", "")).split())[:80]
        email = str(payload.get("email", "")).strip().lower()
        purpose = str(payload.get("purpose", "login"))
        project_id = str(payload.get("project_id", "")).strip()
        if not name or not EMAIL_PATTERN.fullmatch(email):
            send_json(self, 400, {"error": "Nhập tên và email hợp lệ."})
            return
        if purpose not in ("login", "creator-recovery"):
            send_json(self, 400, {"error": "Mục đích xác minh không hợp lệ."})
            return
        if purpose == "creator-recovery" and not is_loopback_request(self):
            send_json(self, 403, {
                "error": "Chỉ có thể khôi phục quyền người quản lý trên máy đang chạy máy chủ.",
                "retry_required": True,
            })
            return
        if not email_is_configured():
            send_json(self, 503, {"error": "Máy chủ chưa cấu hình dịch vụ gửi mã xác minh."})
            return
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
            owned_projects = [
                project for project in group_data.get("projects", [])
                if isinstance(project, dict)
                and str(project.get("creator_email", "")).casefold() == email.casefold()
            ]
            if purpose == "creator-recovery":
                project_id = str(group_data.get("active_project_id", "")).strip()
            elif project_id:
                selected_project = next((
                    project for project in group_data.get("projects", [])
                    if isinstance(project, dict)
                    and str(project.get("id", "")) == project_id
                    and str(project.get("creator_email", "")).casefold() == email.casefold()
                ), None)
                if not selected_project:
                    send_json(self, 403, {
                        "error": "Dự án không thuộc tài khoản người quản lý này."
                    })
                    return
            elif owned_projects:
                project_id = str(owned_projects[0].get("id", "")).strip()
            elif (
                not group_data.get("primary_creator_email")
                or email.casefold() == str(group_data.get("primary_creator_email", "")).casefold()
            ):
                project_id = str(group_data.get("active_project_id", "")).strip()
            else:
                project_id = ""
        is_new_manager = bool(
            purpose == "login"
            and not owned_projects
            and (
                not group_data.get("primary_creator_email")
                or email.casefold()
                != str(group_data.get("primary_creator_email", "")).casefold()
            )
        )
        if not allow_email_send(self.client_address[0], email):
            send_json(self, 429, {"error": "Đã gửi quá nhiều email gần đây. Vui lòng thử lại sau."})
            return
        code = "%06d" % secrets.randbelow(1000000)
        with AUTH_LOCK:
            previous = AUTH_CODES.get(email)
            if previous and time.time() - previous["created_at"] < 45:
                send_json(self, 429, {"error": "Đợi một chút trước khi yêu cầu mã mới."})
                return
            AUTH_CODES[email] = {
                "code": code,
                "name": name,
                "created_at": time.time(),
                "ip": self.client_address[0],
                "attempts": 0,
                "purpose": purpose,
                "project_id": project_id,
            }
        try:
            verification_title, verification_body = format_verification_email(name, code)
            if is_new_manager:
                verification_body += (
                    "\n\nMã lớp: Mã lớp riêng sẽ được cấp sau khi xác minh email."
                )
            send_email(
                email,
                verification_title,
                verification_body,
                project_id=project_id,
                include_class_code=not is_new_manager,
            )
        except RuntimeError as error:
            with AUTH_LOCK:
                AUTH_CODES.pop(email, None)
            send_json(self, 502, {"error": str(error)})
            return
        send_json(self, 200, {"ok": True, "message": "Đã gửi mã xác minh tới email."})
        return
    if path == "/api/auth/verify-code":
        try:
            payload = read_request_json(self, 16 * 1024)
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        name = " ".join(str(payload.get("name", "")).split())[:80]
        email = str(payload.get("email", "")).strip().lower()
        code = str(payload.get("code", "")).strip()
        project_id = str(payload.get("project_id", "")).strip()
        project_pin = str(payload.get("project_pin", "")).strip()
        with AUTH_LOCK:
            challenge = AUTH_CODES.get(email)
            if not challenge or challenge["created_at"] + AUTH_CODE_TTL_SECONDS < time.time():
                AUTH_CODES.pop(email, None)
                send_json(self, 401, {
                    "error": "Mã đã hết hạn hoặc phiên xác minh đã được làm mới. Hãy gửi mã mới.",
                    "retry_required": True,
                })
                return
            if challenge["name"] != name:
                send_json(self, 400, {
                    "error": "Tên phải giống với tên đã nhập khi yêu cầu mã xác minh."
                })
                return
            if not hmac.compare_digest(challenge["code"], code):
                challenge["attempts"] += 1
                if challenge["attempts"] >= AUTH_CODE_MAX_ATTEMPTS:
                    AUTH_CODES.pop(email, None)
                    send_json(self, 401, {
                        "error": "Bạn đã nhập sai mã quá nhiều lần. Hãy gửi mã mới.",
                        "retry_required": True,
                    })
                    return
                send_json(self, 401, {
                    "error": "Mã xác minh chưa đúng. Bạn còn %s lần thử."
                    % (AUTH_CODE_MAX_ATTEMPTS - challenge["attempts"])
                })
                return
            purpose = challenge.get("purpose", "login")
            if purpose == "creator-recovery" and not is_loopback_request(self):
                send_json(self, 403, {
                    "error": "Chỉ có thể khôi phục quyền người quản lý trên máy đang chạy máy chủ."
                })
                return
            if purpose == "login":
                project_id = str(challenge.get("project_id", project_id)).strip()
            del AUTH_CODES[email]
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
            all_projects = [
                project for project in group_data.get("projects", [])
                if isinstance(project, dict)
            ]
            primary_email = str(group_data.get("primary_creator_email", "")).casefold()
            is_primary_email = email.casefold() == primary_email
            projects = [
                project for project in all_projects
                if str(project.get("creator_email", "")).casefold() == email.casefold()
            ]
            if purpose == "creator-recovery":
                previous_primary_email = str(group_data.get("primary_creator_email", "")).casefold()
                selected_project = next((
                    project for project in all_projects
                    if str(project.get("id", "")) == project_id
                ), None)
                if not selected_project:
                    selected_project = next((
                        project for project in all_projects
                        if str(project.get("id", ""))
                        == str(group_data.get("active_project_id", ""))
                    ), None)
                if not selected_project:
                    send_json(self, 404, {"error": "Không tìm thấy dự án cần khôi phục."})
                    return
                group_data["primary_creator_email"] = email
                group_data["creator_emails"] = [email]
                for project in all_projects:
                    if (
                        str(project.get("creator_email", "")).casefold()
                        == previous_primary_email
                        or not str(project.get("creator_email", "")).strip()
                    ):
                        project["creator_email"] = email
                        project.setdefault("creator_name", name)
                selected_project["creator_email"] = email
                selected_project["creator_name"] = name
                project_id = str(selected_project["id"])
                member = next((
                    item for item in group_data["members"]
                    if isinstance(item, dict)
                    and str(item.get("email", "")).casefold() == email
                ), None)
                if not member:
                    member = {
                        "id": secrets.token_hex(8),
                        "name": name,
                        "email": email,
                        "projectId": project_id,
                        "points": None,
                    }
                    group_data["members"].append(member)
                name = str(selected_project.get("creator_name", member.get("name", name)))
                group_data["revision"] += 1
                write_group_data(group_data)
                role = "creator"
                is_primary_creator = True
            else:
                selected_project = next((
                    project for project in projects
                    if str(project.get("id", "")) == project_id
                ), None) if project_id else None
                if not selected_project and project_id and (
                    not primary_email or is_primary_email
                ):
                    selected_project = next((
                        project for project in all_projects
                        if str(project.get("id", "")) == project_id
                        and not str(project.get("creator_email", "")).strip()
                    ), None)
                if not selected_project and not project_id and projects:
                    selected_project = projects[0]
                    project_id = str(selected_project.get("id", ""))
                if not selected_project and not primary_email:
                    active_project_id = str(group_data.get("active_project_id", "")).strip()
                    selected_project = next((
                        project for project in all_projects
                        if str(project.get("id", "")) == active_project_id
                        and not str(project.get("creator_email", "")).strip()
                    ), None)
                    if selected_project:
                        project_id = str(selected_project.get("id", ""))
                if not selected_project and is_primary_email:
                    active_project_id = str(group_data.get("active_project_id", "")).strip()
                    selected_project = next((
                        project for project in all_projects
                        if str(project.get("id", "")) == active_project_id
                        and not str(project.get("creator_email", "")).strip()
                    ), None)
                    if selected_project:
                        project_id = str(selected_project.get("id", ""))
                if selected_project and project_pin:
                    saved_project_pin = str(selected_project.get("pin", "")).strip()
                    if (
                        not re.fullmatch(r"[0-9]{6}", project_pin)
                        or not hmac.compare_digest(project_pin, saved_project_pin)
                    ):
                        send_json(self, 403, {"error": "Mã PIN dự án không đúng."})
                        return

            if purpose == "creator-recovery":
                pass
            elif purpose == "login" and not primary_email:
                group_data["primary_creator_email"] = email
                group_data["creator_emails"] = [email]
                if not selected_project:
                    project_id = "project-" + secrets.token_hex(8)
                    selected_project = {
                        "id": project_id,
                        "name": "Dự án chính",
                        "pin": create_unique_group_pin(group_data),
                        "creator_email": email,
                        "creator_name": name,
                        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    }
                    group_data["projects"].append(selected_project)
                else:
                    selected_project["creator_email"] = email
                    selected_project["pin"] = create_unique_group_pin(
                        group_data,
                        str(selected_project.get("pin", "")),
                    )
                selected_project["creator_name"] = get_project_creator_name(
                    selected_project,
                    group_data["members"],
                    name,
                )
                name = selected_project["creator_name"]
                group_data["join_pin"] = str(selected_project["pin"])
                role = "creator"
                is_primary_creator = True
                if not any(
                    isinstance(member, dict)
                    and str(member.get("email", "")).casefold() == email
                    and str(member.get("projectId", project_id)) == project_id
                    for member in group_data["members"]
                ):
                    group_data["members"].append({
                        "id": secrets.token_hex(8),
                        "name": name,
                        "email": email,
                        "projectId": project_id,
                        "points": None,
                    })
                write_group_data(group_data)
            elif purpose == "login" and selected_project:
                changed = False
                if not str(selected_project.get("creator_email", "")).strip():
                    selected_project["creator_email"] = email
                    changed = True
                creator_name = get_project_creator_name(
                    selected_project,
                    group_data["members"],
                    name,
                )
                if str(selected_project.get("creator_name", "")).strip() != creator_name:
                    selected_project["creator_name"] = creator_name
                    changed = True
                name = creator_name
                role = "creator"
                is_primary_creator = is_primary_email
                if is_primary_email and not projects:
                    group_data["creator_emails"] = [email]
                    changed = True
                if changed:
                    write_group_data(group_data)
            else:
                if not selected_project:
                    project_id = "project-" + secrets.token_hex(8)
                    existing_project_ids = {
                        str(project.get("id", "")) for project in all_projects
                    }
                    while project_id in existing_project_ids:
                        project_id = "project-" + secrets.token_hex(8)
                    project_pin = create_unique_group_pin(group_data)
                    selected_project = {
                        "id": project_id,
                        "name": "Dự án chính",
                        "pin": project_pin,
                        "creator_email": email,
                        "creator_name": name,
                        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    }
                    group_data["projects"].append(selected_project)
                    role = "creator"
                    is_primary_creator = False
                    write_group_data(group_data)
                else:
                    send_json(self, 403, {
                        "error": "Email này không sở hữu dự án đã chọn."
                    })
                    return
        if role == "creator" and project_id:
            group_data["active_project_id"] = project_id
            write_group_data(group_data)
        token = secrets.token_urlsafe(32)
        session = {
            "name": name,
            "email": email,
            "role": role,
            "is_primary_creator": is_primary_creator,
            "active_project_id": project_id if role == "creator" else "",
            "expires_at": time.time() + AUTH_SESSION_TTL_SECONDS,
        }
        with AUTH_LOCK:
            AUTH_SESSIONS[token] = session
        secure_cookie = "; Secure" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else ""
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Set-Cookie",
            "group_session=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%s%s"
            % (token, AUTH_SESSION_TTL_SECONDS, secure_cookie),
        )
        body = json.dumps({
            "ok": True,
            "user": {
                "name": name,
                "email": email,
                "role": role,
                "is_primary_creator": is_primary_creator,
                "active_project_id": project_id if role == "creator" else "",
                **({
                    "join_pin": str(
                        selected_project.get("pin", group_data.get("join_pin", ""))
                        if role == "creator" and selected_project else group_data.get("join_pin", "")
                    ).strip()
                } if role == "creator" else {}),
            },
        }, ensure_ascii=False).encode("utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return
    if path == "/api/auth/logout":
        token = ""
        for part in self.headers.get("Cookie", "").split(";"):
            key, separator, value = part.strip().partition("=")
            if separator and key == "group_session":
                token = value
                break
        with AUTH_LOCK:
            AUTH_SESSIONS.pop(token, None)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Set-Cookie", "group_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")
        body = b'{"ok":true}'
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return
    if path == "/api/creators/request":
        user = get_session_user(self)
        send_json(self, 403, {"error": "Hệ thống chỉ có một trưởng nhóm duy nhất."})
        return
    if path == "/api/creators/approve":
        send_json(self, 403, {"error": "Không thể tạo hoặc duyệt người quản lý thứ hai."})
        return

