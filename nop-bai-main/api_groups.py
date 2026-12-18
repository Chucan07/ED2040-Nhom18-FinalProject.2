from datetime import datetime
from urllib.parse import urlsplit
import hmac
import secrets

from server6 import (
    GROUP_DATA_LOCK,
    MAX_GROUP_DATA_SIZE,
    SAFE_ASSIGNMENT_TOKEN,
    SAFE_ID,
    get_session_user,
    get_shared_assignment,
    get_storage_directory,
    get_submissions,
    is_creator,
    notify_submission_saved,
    parse_deadline,
    read_group_data,
    read_request_json,
    send_json,
    user_can_access_task,
    write_group_data,
)


def handle_post(self, path):
    if path == "/api/group/data":
        user = get_session_user(self)
        if not is_creator(user):
            send_json(self, 403, {"error": "Chỉ người quản lý được cập nhật dữ liệu nhóm."})
            return
        try:
            payload = read_request_json(self, MAX_GROUP_DATA_SIZE)
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        submitted_data = payload.get("data")
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
            if (
                not isinstance(submitted_data, dict)
                or not isinstance(submitted_data.get("members"), list)
                or not isinstance(submitted_data.get("tasks"), list)
                or not isinstance(submitted_data.get("evaluations", []), list)
            ):
                send_json(self, 400, {"error": "Dữ liệu nhóm không đúng định dạng."})
                return
            try:
                base_revision = max(0, int(payload.get("revision", 0)))
            except (TypeError, ValueError):
                base_revision = 0
            active_project_id = str(user.get("active_project_id") or group_data.get("active_project_id", "")).strip()
            task_ids_in_other_projects = {
                str(task.get("id", ""))
                for task in group_data.get("tasks", [])
                if isinstance(task, dict)
                and str(task.get("projectId", active_project_id)) != active_project_id
            }
            if any(
                isinstance(task, dict)
                and str(task.get("id", "")) in task_ids_in_other_projects
                for task in submitted_data["tasks"]
            ):
                send_json(self, 409, {
                    "error": "Mã công việc đã được sử dụng trong một dự án khác."
                })
                return
            submitted_members = []
            for member in submitted_data["members"]:
                if isinstance(member, dict):
                    member["projectId"] = active_project_id
                    submitted_members.append(member)
            submitted_emails = {
                str(member.get("email", "")).casefold()
                for member in submitted_members
                if isinstance(member, dict) and member.get("email")
            }
            for member in group_data["members"]:
                if (
                    isinstance(member, dict)
                    and str(member.get("projectId", active_project_id)) == active_project_id
                    and isinstance(member.get("joined_revision"), int)
                    and not isinstance(member.get("joined_revision"), bool)
                    and member["joined_revision"] > base_revision
                    and str(member.get("email", "")).casefold() not in submitted_emails
                ):
                    submitted_members.append(member)
            group_data["members"] = [
                member for member in group_data["members"]
                if not (
                    isinstance(member, dict)
                    and str(member.get("projectId", active_project_id)) == active_project_id
                )
            ] + submitted_members
            submitted_tasks = []
            for task in submitted_data["tasks"]:
                if isinstance(task, dict):
                    task["projectId"] = active_project_id
                    submitted_tasks.append(task)
            submitted_evaluations = []
            for evaluation in submitted_data.get("evaluations", []):
                if isinstance(evaluation, dict):
                    evaluation["projectId"] = active_project_id
                    submitted_evaluations.append(evaluation)
            group_data["tasks"] = [
                task for task in group_data.get("tasks", [])
                if not (
                    isinstance(task, dict)
                    and str(task.get("projectId", active_project_id)) == active_project_id
                )
            ] + submitted_tasks
            group_data["evaluations"] = [
                evaluation for evaluation in group_data.get("evaluations", [])
                if not (
                    isinstance(evaluation, dict)
                    and str(evaluation.get("projectId", active_project_id)) == active_project_id
                )
            ] + submitted_evaluations
            used_tokens = set()
            task_tokens = {}
            for task in group_data["tasks"]:
                if not isinstance(task, dict) or not SAFE_ID.fullmatch(str(task.get("id", ""))):
                    continue
                if str(task.get("projectId", active_project_id)) != active_project_id:
                    share_token = task.get("shareToken", "")
                    if (
                        isinstance(share_token, str)
                        and SAFE_ASSIGNMENT_TOKEN.fullmatch(share_token)
                    ):
                        used_tokens.add(share_token)
                    continue
                share_token = task.get("shareToken", "")
                if (
                    not isinstance(share_token, str)
                    or not SAFE_ASSIGNMENT_TOKEN.fullmatch(share_token)
                    or share_token in used_tokens
                ):
                    share_token = secrets.token_urlsafe(32)
                    task["shareToken"] = share_token
                used_tokens.add(share_token)
                task_tokens[task["id"]] = share_token
            group_data["revision"] += 1
            write_group_data(group_data)
            revision = group_data["revision"]
        send_json(self, 200, {
            "ok": True,
            "revision": revision,
            "members": [
                member for member in group_data["members"]
                if isinstance(member, dict)
                and str(member.get("projectId", active_project_id)) == active_project_id
            ],
            "task_tokens": task_tokens,
        })
        return
    if path == "/api/assignment":
        try:
            payload = read_request_json(self, 256 * 1024)
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return
        task_id = str(payload.get("task_id", ""))
        user = get_session_user(self)
        pin_member_access = bool(user and user.get("group_pin_access"))
        assignment = get_shared_assignment(self, task_id)
        if not assignment:
            send_json(self, 403, {"error": "Liên kết công việc không hợp lệ hoặc đã bị thu hồi."})
            return
        try:
            progress_value = payload.get("progress")
            if isinstance(progress_value, bool) or str(progress_value) not in ("0", "50", "100"):
                raise ValueError
            progress = int(payload.get("progress"))
        except (TypeError, ValueError):
            send_json(self, 400, {"error": "Tiến độ công việc không hợp lệ."})
            return
        link_submissions = payload.get("linkSubmissions")
        if progress not in (0, 50, 100) or not isinstance(link_submissions, list) or len(link_submissions) > 200:
            send_json(self, 400, {"error": "Tiến độ hoặc danh sách liên kết bài nộp không hợp lệ."})
            return
        clean_submissions = []
        used_attempts = set()
        for submission in link_submissions:
            if not isinstance(submission, dict):
                send_json(self, 400, {"error": "Một liên kết bài nộp không hợp lệ."})
                return
            try:
                attempt = int(submission.get("attempt"))
                submitted_url = str(submission.get("url", ""))
                parsed_submission_url = urlsplit(submitted_url)
            except (TypeError, ValueError):
                send_json(self, 400, {"error": "Thông tin liên kết bài nộp không hợp lệ."})
                return
            if (
                not 1 <= attempt <= 9999
                or attempt in used_attempts
                or parsed_submission_url.scheme not in ("http", "https")
                or not parsed_submission_url.netloc
                or len(submitted_url) > 2048
                or submission.get("saved") not in (True, False)
            ):
                send_json(self, 400, {"error": "Thông tin liên kết bài nộp không hợp lệ."})
                return
            used_attempts.add(attempt)
            clean_submissions.append({
                "attempt": attempt,
                "url": submitted_url,
                "saved": submission["saved"],
            })
        with GROUP_DATA_LOCK:
            group_data = read_group_data()
            task = next((
                item for item in group_data["tasks"]
                if isinstance(item, dict)
                and item.get("id") == task_id
                and (
                    (
                        pin_member_access
                        and user_can_access_task(
                            user, task_id, str(item.get("owner", ""))
                        )
                    )
                    or (
                        isinstance(item.get("shareToken"), str)
                        and hmac.compare_digest(
                            item["shareToken"],
                            self.headers.get("X-Assignment-Token", ""),
                        )
                    )
                )
            ), None)
            if not task:
                send_json(self, 403, {"error": "Liên kết công việc không hợp lệ hoặc đã bị thu hồi."})
                return
            previous_links = task.get("linkSubmissions", [])
            if not isinstance(previous_links, list):
                previous_links = []
            previous_by_attempt = {
                item.get("attempt"): item
                for item in previous_links
                if isinstance(item, dict) and isinstance(item.get("attempt"), int)
            }
            if any(
                item.get("saved") is True
                and not any(
                    submitted["attempt"] == item.get("attempt")
                    and submitted["url"] == item.get("url")
                    for submitted in clean_submissions
                )
                for item in previous_links
                if isinstance(item, dict)
            ):
                send_json(self, 409, {"error": "Liên kết bài nộp đã lưu cố định không thể xóa."})
                return
            try:
                task_deadline = str(task.get("deadline", ""))
                task_deadline_time = str(task.get("deadlineTime") or "23:59")
                deadline_at = parse_deadline(task_deadline, task_deadline_time)
                directory = get_storage_directory(task_id, str(task.get("owner", "")))
                existing_files = (
                    get_submissions(directory, task_deadline, task_deadline_time)
                    if directory.exists()
                    else []
                )
            except ValueError as error:
                send_json(self, 400, {"error": str(error)})
                return
            next_attempt = max(
                [
                    *(file["attempt"] for file in existing_files),
                    *previous_by_attempt.keys(),
                ],
                default=0,
            ) + 1
            saved_submissions = []
            submitted_at = datetime.now().astimezone().isoformat(timespec="seconds")
            for submission in clean_submissions:
                old_submission = previous_by_attempt.get(submission["attempt"])
                if old_submission and old_submission.get("url") == submission["url"]:
                    if old_submission.get("saved") is True and submission["saved"] is not True:
                        send_json(self, 409, {"error": "Liên kết bài nộp đã lưu cố định không thể xóa."})
                        return
                    saved_submissions.append({
                        **submission,
                        "submitted_at": old_submission.get("submitted_at"),
                        "late": old_submission.get("late") is True,
                        "saved": old_submission.get("saved") is True or submission["saved"],
                    })
                    continue
                if old_submission and old_submission.get("saved") is True:
                    send_json(self, 409, {"error": "Liên kết bài nộp đã lưu cố định không thể thay đổi."})
                    return
                if old_submission is None and submission["attempt"] != next_attempt:
                    send_json(self, 409, {"error": "Lượt nộp mới phải tiếp nối lượt nộp hiện tại."})
                    return
                if old_submission is None:
                    next_attempt += 1
                saved_submissions.append({
                    **submission,
                    "submitted_at": submitted_at,
                    "late": datetime.fromisoformat(submitted_at) > deadline_at,
                })
            if (
                previous_links != saved_submissions
                or payload.get("reviewStatus") == "pending"
            ):
                task["reviewStatus"] = "pending"
                task.pop("completed", None)
            task["progress"] = progress
            task["linkSubmissions"] = saved_submissions
            group_data["revision"] += 1
            write_group_data(group_data)
            newly_saved_links = []
            for submission in saved_submissions:
                if submission.get("saved") is not True:
                    continue
                old_submission = previous_by_attempt.get(submission["attempt"])
                if old_submission and old_submission.get("saved") is True:
                    continue
                if old_submission is None or old_submission.get("saved") is not True:
                    newly_saved_links.append(submission)
            for submission in newly_saved_links:
                submitter_name = str(user.get("name", task.get("owner", "Người nộp"))) if user else str(task.get("owner", "Người nộp"))
                submitter_email = str(user.get("email", "")).strip() if user else str(task.get("ownerEmail", "")).strip()
                sent, notification_error = notify_submission_saved(
                    task,
                    submitter_name,
                    submitter_email,
                    "liên kết bài làm",
                    submission,
                )
                if not sent:
                    print("Không gửi được email thông báo bài nộp liên kết: %s" % notification_error)
            response_task = dict(task)
            response_task.pop("shareToken", None)
            evaluations = [
                evaluation for evaluation in group_data.get("evaluations", [])
                if isinstance(evaluation, dict) and evaluation.get("taskId") == task_id
            ]
        send_json(self, 200, {
            "ok": True,
            "task": response_task,
            "evaluations": evaluations,
        })
        return

