from server_settings import (
    AUTH_LOCK,
    AUTH_SESSIONS,
    GROUP_DATA_FILE,
    GROUP_DATA_LOCK,
    GROUP_PIN_ATTEMPTS,
    GROUP_PIN_ATTEMPT_LIMIT,
    GROUP_PIN_ATTEMPT_LOCK,
    GROUP_PIN_ATTEMPT_WINDOW_SECONDS,
    PUBLIC_BASE_URL,
    SAFE_ASSIGNMENT_TOKEN,
    SAFE_ID,
    datetime,
    hmac,
    ipaddress,
    json,
    normalize_public_base_url,
    os,
    quote,
    re,
    secrets,
    time,
)


def make_assignment_url(task, base_url=None):
    base_url = PUBLIC_BASE_URL if base_url is None else normalize_public_base_url(base_url)
    task_id = str(task.get("id", ""))
    token = str(task.get("shareToken", ""))
    if (
        not base_url
        or not SAFE_ID.fullmatch(task_id)
        or not SAFE_ASSIGNMENT_TOKEN.fullmatch(token)
    ):
        return ""
    return "%s/#assignment=%s&token=%s" % (
        base_url,
        quote(task_id, safe=""),
        quote(token, safe=""),
    )


def get_task_assignment_url(task_id, project_id=None):
    if not PUBLIC_BASE_URL:
        return ""
    with GROUP_DATA_LOCK:
        task = next((
            item for item in read_group_data().get("tasks", [])
            if isinstance(item, dict)
            and str(item.get("id", "")) == str(task_id)
            and (
                project_id is None
                or str(item.get("projectId", "")) == str(project_id)
            )
        ), None)
    return make_assignment_url(task) if task else ""


def read_group_data():
    data = read_json_file(GROUP_DATA_FILE, {})
    if not isinstance(data, dict):
        raise RuntimeError("Dữ liệu nhóm trên máy chủ không hợp lệ.")
    data.setdefault("members", [])
    data.setdefault("tasks", [])
    data.setdefault("evaluations", [])
    data.setdefault("primary_creator_email", "")
    data.setdefault("creator_emails", [])
    data.setdefault("creator_requests", [])
    data.setdefault("revision", 0)
    had_projects = isinstance(data.get("projects"), list) and bool(data["projects"])
    had_legacy_roster_project = bool(str(data.get("legacy_roster_project_id", "")).strip())
    migrate_projects(data)
    if not had_legacy_roster_project and data.get("projects"):
        data["legacy_roster_project_id"] = str(data["projects"][0]["id"])
    if not had_projects or not had_legacy_roster_project:
        write_group_data(data)
    return data


def create_group_pin(previous_pin=""):
    while True:
        pin = "%06d" % secrets.randbelow(1000000)
        if pin != previous_pin:
            return pin


def create_unique_group_pin(data, previous_pin=""):
    used_pins = {
        str(project.get("pin", "")).strip()
        for project in data.get("projects", [])
        if isinstance(project, dict)
    }
    while True:
        pin = create_group_pin(previous_pin)
        if pin not in used_pins:
            return pin


def migrate_projects(data):
    projects = data.get("projects")
    if not isinstance(projects, list):
        projects = []
    if not projects:
        old_pin = str(data.get("join_pin", "")).strip()
        if not re.fullmatch(r"[0-9]{6}", old_pin):
            old_pin = create_group_pin()
        default_id = "project-" + secrets.token_hex(8)
        projects = [{
            "id": default_id,
            "name": "Dự án chính",
            "pin": old_pin,
            "creator_email": str(data.get("primary_creator_email", "")).strip().lower(),
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }]
        data["projects"] = projects
        data["active_project_id"] = default_id
        data["join_pin"] = old_pin
        for task in data.get("tasks", []):
            if isinstance(task, dict) and not task.get("projectId"):
                task["projectId"] = default_id
        for evaluation in data.get("evaluations", []):
            if isinstance(evaluation, dict) and not evaluation.get("projectId"):
                evaluation["projectId"] = default_id
        for member in data.get("members", []):
            if isinstance(member, dict) and not member.get("projectId"):
                member["projectId"] = default_id
    else:
        if not data.get("active_project_id"):
            data["active_project_id"] = projects[0]["id"]
    data["projects"] = [
        project for project in projects
        if isinstance(project, dict)
        and SAFE_ID.fullmatch(str(project.get("id", "")))
        and str(project.get("name", "")).strip()
    ]
    if not data["projects"]:
        return
    used_pins = set()
    for project in data["projects"]:
        pin = str(project.get("pin", "")).strip()
        if not re.fullmatch(r"[0-9]{6}", pin) or pin in used_pins:
            pin = create_group_pin()
            while pin in used_pins:
                pin = create_group_pin()
            project["pin"] = pin
        used_pins.add(pin)
    project_ids = {project["id"] for project in data["projects"]}
    active_project_id = str(data.get("active_project_id", ""))
    if active_project_id not in project_ids:
        data["active_project_id"] = data["projects"][0]["id"]
    legacy_project_id = str(data["projects"][0]["id"])
    for member in data.get("members", []):
        if isinstance(member, dict) and not str(member.get("projectId", "")).strip():
            member["projectId"] = legacy_project_id
    for task in data.get("tasks", []):
        if isinstance(task, dict) and not str(task.get("projectId", "")).strip():
            task["projectId"] = legacy_project_id
    for evaluation in data.get("evaluations", []):
        if isinstance(evaluation, dict) and not str(evaluation.get("projectId", "")).strip():
            evaluation["projectId"] = legacy_project_id
    active_project = next(
        (project for project in data["projects"] if project["id"] == data["active_project_id"]),
        None,
    )
    if active_project:
        project_pin = str(active_project.get("pin", "")).strip()
        if not re.fullmatch(r"[0-9]{6}", project_pin):
            project_pin = create_group_pin()
            active_project["pin"] = project_pin
        data["join_pin"] = project_pin


def allow_group_pin_attempt(client_ip, now=None):
    current_time = time.time() if now is None else now
    cutoff = current_time - GROUP_PIN_ATTEMPT_WINDOW_SECONDS
    with GROUP_PIN_ATTEMPT_LOCK:
        for key in list(GROUP_PIN_ATTEMPTS):
            attempts = GROUP_PIN_ATTEMPTS[key]
            while attempts and attempts[0] <= cutoff:
                attempts.popleft()
            if not attempts:
                del GROUP_PIN_ATTEMPTS[key]
        attempts = GROUP_PIN_ATTEMPTS[client_ip]
        if len(attempts) >= GROUP_PIN_ATTEMPT_LIMIT:
            return False
        attempts.append(current_time)
        return True


def clear_group_pin_attempts(client_ip):
    with GROUP_PIN_ATTEMPT_LOCK:
        GROUP_PIN_ATTEMPTS.pop(client_ip, None)


def write_group_data(data):
    write_json_file(GROUP_DATA_FILE, data)


def get_session_user(handler):
    cookie_header = handler.headers.get("Cookie", "")
    token = ""
    for part in cookie_header.split(";"):
        key, separator, value = part.strip().partition("=")
        if separator and key == "group_session":
            token = value
            break
    if not token:
        return None
    with AUTH_LOCK:
        session = AUTH_SESSIONS.get(token)
        if not session:
            return None
        if session["expires_at"] <= time.time():
            del AUTH_SESSIONS[token]
            return None
        user = dict(session)
    if "active_project_id" not in user:
        with GROUP_DATA_LOCK:
            active_project_id = str(read_group_data().get("active_project_id", "")).strip()
        user["active_project_id"] = active_project_id
    with GROUP_DATA_LOCK:
        group_data = read_group_data()
    if user.get("role") == "group_pin_member":
        active_project_id = str(user.get("active_project_id") or "").strip()
        project = next((
            item for item in group_data.get("projects", [])
            if isinstance(item, dict) and str(item.get("id", "")) == active_project_id
        ), None)
        if not project:
            return None
        project_pin = str(project.get("pin", "")).strip()
        if not hmac.compare_digest(
            str(user.get("join_pin", "")),
            project_pin,
        ):
            return None
        member = next((
            item for item in group_data.get("members", [])
            if isinstance(item, dict)
            and str(item.get("projectId", active_project_id)) == active_project_id
            and str(item.get("email", "")).casefold() == user["email"].casefold()
        ), None)
        if not member:
            return None
        user["name"] = str(member.get("name", user["name"]))
        user["role"] = "member"
        user["group_pin_access"] = True
        user["is_primary_creator"] = False
        return user
    email = str(user["email"]).casefold()
    active_project_id = str(
        user.get("active_project_id") or group_data.get("active_project_id", "")
    ).strip()
    active_project = next((
        project for project in group_data.get("projects", [])
        if isinstance(project, dict)
        and str(project.get("id", "")) == active_project_id
    ), None)
    project_owner = str(active_project.get("creator_email", "")).casefold() if active_project else ""
    is_primary_creator = email == str(group_data.get("primary_creator_email", "")).casefold()
    if active_project and (
        project_owner == email
        or (is_primary_creator and not project_owner)
    ):
        user["role"] = "creator"
        user["is_primary_creator"] = is_primary_creator
        user["active_project_id"] = active_project_id
        user["name"] = get_project_creator_name(
            active_project,
            group_data.get("members", []),
            user["name"],
        )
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
            and (
                str(evaluation.get("projectId", active_project_id)) == active_project_id
                or evaluation.get("taskId") in task_ids
            )
        ]
    else:
        member = next((
            item for item in group_data.get("members", [])
            if isinstance(item, dict)
            and str(item.get("email", "")).casefold() == email
            and (
                not active_project_id
                or str(item.get("projectId", active_project_id)) == active_project_id
            )
        ), None)
        if not member:
            return None
        user["name"] = str(member.get("name", user["name"]))
        user["role"] = "member"
        user["is_primary_creator"] = False
    return user


def is_creator(user):
    return bool(user and user.get("role") == "creator")


def get_project_creator_name(project, members, fallback=""):
    project_id = str(project.get("id", ""))
    creator_email = str(project.get("creator_email", "")).casefold()
    creator_member = next((
        member for member in members
        if creator_email
        and isinstance(member, dict)
        and str(member.get("projectId", project_id)) == project_id
        and str(member.get("email", "")).casefold() == creator_email
    ), None)
    return (
        str(project.get("creator_name", "")).strip()
        or (str(creator_member.get("name", "")).strip() if creator_member else "")
        or str(fallback).strip()
        or "Người quản lý"
    )


def is_loopback_request(handler):
    if any(handler.headers.get(name) for name in (
        "Forwarded",
        "X-Forwarded-For",
        "X-Forwarded-Host",
        "X-Forwarded-Proto",
    )):
        return False
    try:
        return ipaddress.ip_address(handler.client_address[0]).is_loopback
    except ValueError:
        return False


def user_can_access_task(user, task_id, owner):
    if not user:
        return False
    with GROUP_DATA_LOCK:
        group_data = read_group_data()
    active_project_id = str(user.get("active_project_id", "")).strip()
    project_tasks = [
        task for task in group_data.get("tasks", [])
        if isinstance(task, dict)
        and str(task.get("projectId", active_project_id)) == active_project_id
    ]
    if is_creator(user):
        return any(
            task.get("id") == task_id
            and str(task.get("owner", "")).casefold() == owner.casefold()
            for task in project_tasks
        )
    members = [
        member for member in group_data.get("members", [])
        if isinstance(member, dict)
        and str(member.get("projectId", active_project_id)) == active_project_id
        and str(member.get("email", "")).casefold() == user["email"].casefold()
    ]
    member_names = {str(member.get("name", "")).casefold() for member in members}
    if owner.casefold() not in member_names:
        return False
    return any(
        isinstance(task, dict)
        and task.get("id") == task_id
        and str(task.get("owner", "")).casefold() == owner.casefold()
        and (
            str(task.get("ownerEmail", "")).casefold() == user["email"]
            or (
                not task.get("ownerEmail")
                and len([
                    member for member in group_data.get("members", [])
                    if isinstance(member, dict)
                    and str(member.get("projectId", active_project_id)) == active_project_id
                    and str(member.get("name", "")).casefold() == owner.casefold()
                ]) == 1
            )
        )
        for task in group_data.get("tasks", [])
    )


def get_shared_assignment(handler, task_id):
    user = get_session_user(handler)
    if (
        user and user.get("group_pin_access")
        and SAFE_ID.fullmatch(task_id)
    ):
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
        task = next((
            item for item in group_data.get("tasks", [])
            if isinstance(item, dict)
            and item.get("id") == task_id
            and user_can_access_task(user, task_id, str(item.get("owner", "")))
        ), None)
        if task:
            return task, [
                evaluation for evaluation in group_data.get("evaluations", [])
                if isinstance(evaluation, dict) and evaluation.get("taskId") == task_id
            ]
    token = handler.headers.get("X-Assignment-Token", "")
    if not SAFE_ID.fullmatch(task_id) or not SAFE_ASSIGNMENT_TOKEN.fullmatch(token):
        return None
    with GROUP_DATA_LOCK:
        group_data = read_group_data()
    for task in group_data.get("tasks", []):
        if (
            isinstance(task, dict)
            and task.get("id") == task_id
            and isinstance(task.get("shareToken"), str)
            and hmac.compare_digest(task["shareToken"], token)
        ):
            return task, [
                evaluation for evaluation in group_data.get("evaluations", [])
                if isinstance(evaluation, dict) and evaluation.get("taskId") == task_id
            ]
    return None


def has_task_access(handler, user, task_id, owner):
    if user and user_can_access_task(user, task_id, owner):
        return True
    assignment = get_shared_assignment(handler, task_id)
    return bool(
        assignment
        and str(assignment[0].get("owner", "")).casefold() == owner.casefold()
    )


def read_json_file(path, default):
    try:
        with path.open("r", encoding="utf-8") as file_stream:
            return json.load(file_stream)
    except FileNotFoundError:
        return default
    except (OSError, json.JSONDecodeError) as error:
        print("Không đọc được dữ liệu email %s: %s" % (path.name, error))
        return default


def write_json_file(path, value):
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    with temporary_path.open("w", encoding="utf-8") as file_stream:
        json.dump(value, file_stream, ensure_ascii=False)
    try:
        os.chmod(temporary_path, 0o600)
    except OSError as error:
        print("Không thể giới hạn quyền file email %s: %s" % (path.name, error))
    temporary_path.replace(path)

__all__ = [
    'allow_group_pin_attempt',
    'clear_group_pin_attempts',
    'create_group_pin',
    'create_unique_group_pin',
    'get_project_creator_name',
    'get_session_user',
    'get_shared_assignment',
    'get_task_assignment_url',
    'has_task_access',
    'is_creator',
    'is_loopback_request',
    'make_assignment_url',
    'migrate_projects',
    'read_group_data',
    'read_json_file',
    'user_can_access_task',
    'write_group_data',
    'write_json_file',
]
