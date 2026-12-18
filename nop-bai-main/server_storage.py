from server_data import (
    read_group_data,
)
from server_settings import (
    GROUP_DATA_LOCK,
    ROSTER_UPLOAD_ROOT,
    SAFE_ID,
    SAFE_STORED_NAME,
    UPLOAD_ROOT,
    datetime,
    datetime_time,
    os,
    quote,
    sha256,
    shutil,
    unicodedata,
    unquote,
    urlsplit,
)


def verify_member_update(current_data, submitted_data, user):
    if not isinstance(submitted_data, dict):
        return None
    for key in ("members", "tasks", "evaluations"):
        if not isinstance(submitted_data.get(key), list):
            return None
    member_records = [
        member for member in current_data.get("members", [])
        if isinstance(member, dict) and str(member.get("email", "")).casefold() == user["email"]
    ]
    if submitted_data["members"] != member_records:
        return None
    member_names = {str(member.get("name", "")).casefold() for member in member_records}
    owned_task_ids = {
        task.get("id")
        for task in current_data.get("tasks", [])
        if isinstance(task, dict)
        and (
            str(task.get("ownerEmail", "")).casefold() == user["email"]
            or (
                not task.get("ownerEmail")
                and str(task.get("owner", "")).casefold() in member_names
            )
        )
    }
    owned_evaluations = [
        evaluation for evaluation in current_data.get("evaluations", [])
        if isinstance(evaluation, dict) and evaluation.get("taskId") in owned_task_ids
    ]
    if submitted_data["evaluations"] != owned_evaluations:
        return None
    old_tasks = {task.get("id"): task for task in current_data.get("tasks", []) if isinstance(task, dict)}
    new_tasks = {task.get("id"): task for task in submitted_data["tasks"] if isinstance(task, dict)}
    if (
        len(new_tasks) != len(submitted_data["tasks"])
        or not new_tasks.keys() <= owned_task_ids
        or not member_records
    ):
        return None
    permitted_fields = {"progress", "submissions", "linkSubmissions", "reviewStatus"}
    updates = {}
    for task_id, new_task in new_tasks.items():
        old_task = old_tasks.get(task_id)
        if old_task is None:
            return None
        new_task = new_tasks[task_id]
        old_copy = dict(old_task)
        new_copy = dict(new_task)
        for field in permitted_fields:
            old_copy.pop(field, None)
            new_copy.pop(field, None)
        if old_copy != new_copy:
            return None
        if new_task.get("progress", old_task.get("progress", 0)) not in (0, 50, 100, "0", "50", "100"):
            return None
        try:
            directory = get_storage_directory(
                task_id,
                str(old_task.get("owner", "")),
            )
            expected_submissions = (
                get_submissions(
                    directory,
                    str(old_task.get("deadline", "")),
                    str(old_task.get("deadlineTime", "")),
                )
                if directory.exists()
                else []
            )
        except ValueError:
            return None
        if new_task.get("submissions", []) != expected_submissions:
            return None
        link_submissions = new_task.get("linkSubmissions", [])
        if not isinstance(link_submissions, list) or len(link_submissions) > 9999:
            return None
        seen_attempts = set()
        for submission in link_submissions:
            if not isinstance(submission, dict):
                return None
            attempt = submission.get("attempt")
            url = str(submission.get("url", ""))
            submitted_at = str(submission.get("submitted_at", ""))
            try:
                parsed_url = urlsplit(url)
                datetime.fromisoformat(submitted_at.replace("Z", "+00:00"))
            except ValueError:
                return None
            if (
                not isinstance(attempt, int)
                or not 1 <= attempt <= 9999
                or attempt in seen_attempts
                or parsed_url.scheme not in ("http", "https")
                or not parsed_url.netloc
                or submission.get("saved") not in (True, False)
                or not isinstance(submission.get("late"), bool)
            ):
                return None
            seen_attempts.add(attempt)
        if new_task.get("reviewStatus", old_task.get("reviewStatus")) not in (
            old_task.get("reviewStatus", "pending"),
            "pending",
        ):
            return None
        if old_task.get("reviewStatus") == "approved" and new_task.get("reviewStatus") != "approved":
            return None
        updates[task_id] = new_task
    return updates


def parse_deadline(deadline, deadline_time=""):
    try:
        deadline_date = datetime.strptime(deadline, "%Y-%m-%d").date()
        due_time = (
            datetime.strptime(deadline_time, "%H:%M").time()
            if deadline_time
            else datetime_time(23, 59)
        )
    except ValueError as error:
        raise ValueError("Ngày hoặc giờ hạn nộp không hợp lệ.") from error
    return datetime.combine(deadline_date, due_time).astimezone()


def get_storage_directory(task_id, owner):
    if not SAFE_ID.fullmatch(task_id) or not owner.strip() or len(owner) > 80:
        raise ValueError("Thông tin công việc hoặc thành viên không hợp lệ.")
    owner_name = unicodedata.normalize("NFKC", owner.strip())
    owner_folder = "".join(
        character if character.isalnum() or character in "-_" else "_"
        for character in owner_name
    ).strip("_")[:60]
    owner_folder = owner_folder or "thanh_vien"
    owner_key = sha256(owner.strip().casefold().encode("utf-8")).hexdigest()[:8]
    directory = (UPLOAD_ROOT / (owner_folder + "-" + owner_key) / task_id).resolve()
    if not directory.is_relative_to(UPLOAD_ROOT.resolve()):
        raise ValueError("Đường dẫn lưu bài không hợp lệ.")
    return directory


def get_pending_marker(directory, stored_name):
    return directory / (".pending-" + stored_name)


def get_submissions(directory, deadline, deadline_time=""):
    deadline_at = parse_deadline(deadline, deadline_time)
    files = []
    for path in directory.iterdir():
        if path.is_symlink() or not path.is_file() or not SAFE_STORED_NAME.fullmatch(path.name):
            continue
        prefix, original_name = path.name.split("-", 2)[1:]
        submitted_at = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
        files.append({
            "attempt": int(prefix),
            "stored_name": path.name,
            "original_name": unquote(original_name),
            "submitted_at": submitted_at.isoformat(timespec="seconds"),
            "late": submitted_at > deadline_at,
            "size": path.stat().st_size,
            "saved": not get_pending_marker(directory, path.name).is_file(),
        })
    files.sort(key=lambda item: item["attempt"])
    return files


def get_roster_upload_root(user):
    project_id = str(user.get("active_project_id", "")).strip()
    if not SAFE_ID.fullmatch(project_id):
        raise ValueError("Dự án hiện tại không hợp lệ.")
    with GROUP_DATA_LOCK:
        group_data = read_group_data()
    return get_roster_upload_root_for_project(project_id, group_data)


def get_roster_upload_root_for_project(project_id, group_data):
    project_id = str(project_id).strip()
    if not SAFE_ID.fullmatch(project_id):
        raise ValueError("Dự án không hợp lệ.")
    legacy_roster_project_id = str(group_data.get("legacy_roster_project_id", ""))
    return (
        ROSTER_UPLOAD_ROOT
        if project_id == legacy_roster_project_id
        else ROSTER_UPLOAD_ROOT / project_id
    )


def get_roster_files(root=ROSTER_UPLOAD_ROOT):
    if not root.exists():
        return []
    files = []
    for path in root.iterdir():
        if path.is_symlink() or not path.is_file() or not SAFE_STORED_NAME.fullmatch(path.name):
            continue
        prefix, original_name = path.name.split("-", 2)[1:]
        files.append({
            "attempt": int(prefix),
            "stored_name": path.name,
            "original_name": unquote(original_name),
            "uploaded_at": datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
            "size": path.stat().st_size,
            "saved": not get_pending_marker(root, path.name).exists(),
        })
    files.sort(key=lambda item: item["attempt"])
    return files


def store_roster_file(file_bytes, original_name, root=ROSTER_UPLOAD_ROOT):
    base_name = original_name.replace("\\", "/").rsplit("/", 1)[-1]
    safe_name = "".join(
        character for character in base_name
        if character.isalnum() or character in "._- "
    ).strip(" .")
    if (
        not safe_name.lower().endswith((".xlsx", ".docx", ".csv"))
        or len(safe_name) > 180
    ):
        raise ValueError("Chỉ nhận tên tệp .xlsx, .docx hoặc .csv hợp lệ.")
    encoded_name = quote(safe_name, safe="._-")
    if len(encoded_name) > 220:
        raise ValueError("Tên tệp sau khi mã hóa quá dài.")

    existing_files = get_roster_files(root)
    attempt = max((item["attempt"] for item in existing_files), default=0) + 1
    if attempt > 9999:
        raise ValueError("Đã đạt giới hạn 9999 tệp danh sách lớp.")
    stored_name = "lan-%04d-%s" % (attempt, encoded_name)
    file_path = root / stored_name
    pending_marker = get_pending_marker(root, stored_name)
    created_file = False
    created_marker = False
    try:
        root.mkdir(parents=True, exist_ok=True)
        os.chmod(root, 0o700)
        with file_path.open("xb") as file_stream:
            created_file = True
            file_stream.write(file_bytes)
        os.chmod(file_path, 0o600)
        with pending_marker.open("xb"):
            created_marker = True
        os.chmod(pending_marker, 0o600)
    except OSError:
        if created_file and file_path.exists() and not file_path.is_symlink():
            file_path.unlink()
        if created_marker and pending_marker.exists() and not pending_marker.is_symlink():
            pending_marker.unlink()
        raise
    return {
        "attempt": attempt,
        "stored_name": stored_name,
        "original_name": safe_name,
        "uploaded_at": datetime.fromtimestamp(file_path.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
        "size": file_path.stat().st_size,
        "saved": False,
    }


def get_roster_file_path(stored_name, root=ROSTER_UPLOAD_ROOT):
    if not SAFE_STORED_NAME.fullmatch(stored_name):
        raise ValueError("Tên tệp không hợp lệ.")
    file_path = root / stored_name
    if file_path.is_symlink():
        raise ValueError("Đường dẫn tệp không hợp lệ.")
    resolved_path = file_path.resolve()
    if not resolved_path.is_relative_to(root.resolve()) or not resolved_path.is_file():
        raise FileNotFoundError("Không tìm thấy tệp danh sách lớp.")
    return resolved_path


def remove_roster_file(stored_name, root=ROSTER_UPLOAD_ROOT):
    file_path = get_roster_file_path(stored_name, root)
    pending_marker = get_pending_marker(root, stored_name)
    if pending_marker.is_symlink() or not pending_marker.is_file():
        raise PermissionError("Tệp đã được lưu cố định và không thể xóa.")
    file_path.unlink()
    pending_marker.unlink()


def save_roster_file(stored_name, root=ROSTER_UPLOAD_ROOT):
    file_path = get_roster_file_path(stored_name, root)
    pending_marker = get_pending_marker(root, stored_name)
    if pending_marker.is_symlink():
        raise ValueError("Trạng thái tệp không hợp lệ.")
    if pending_marker.is_file():
        pending_marker.unlink()
    return file_path


def clear_roster_files(root):
    if not root.exists():
        return
    for path in root.iterdir():
        stored_name = path.name
        if stored_name.startswith(".pending-"):
            stored_name = stored_name[len(".pending-"):]
        if not SAFE_STORED_NAME.fullmatch(stored_name):
            continue
        if path.is_symlink():
            raise OSError("Không thể xóa tệp danh sách liên kết không an toàn.")
        if path.is_file():
            path.unlink()


def remove_task_uploads(tasks):
    task_ids = {
        str(task.get("id", ""))
        for task in tasks
        if isinstance(task, dict) and SAFE_ID.fullmatch(str(task.get("id", "")))
    }
    if not task_ids or not UPLOAD_ROOT.exists():
        return
    for owner_directory in UPLOAD_ROOT.iterdir():
        if owner_directory.is_symlink():
            continue
        if not owner_directory.is_dir():
            continue
        for task_directory in owner_directory.iterdir():
            if task_directory.name not in task_ids:
                continue
            if task_directory.is_symlink():
                raise OSError("Không thể xóa thư mục bài nộp liên kết không an toàn.")
            if task_directory.is_dir():
                shutil.rmtree(task_directory)

__all__ = [
    'clear_roster_files',
    'get_pending_marker',
    'get_roster_file_path',
    'get_roster_files',
    'get_roster_upload_root',
    'get_roster_upload_root_for_project',
    'get_storage_directory',
    'get_submissions',
    'parse_deadline',
    'remove_roster_file',
    'remove_task_uploads',
    'save_roster_file',
    'store_roster_file',
    'verify_member_update',
]
