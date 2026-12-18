from server_data import (
    get_task_assignment_url,
    make_assignment_url,
    read_group_data,
    read_json_file,
    write_json_file,
)
from server_settings import (
    EMAIL_PATTERN,
    EMAIL_RATE_LOCK,
    EMAIL_SCHEDULES_FILE,
    EMAIL_SCHEDULE_LOCK,
    EMAIL_SEND_LIMIT_PER_IP,
    EMAIL_SEND_LIMIT_PER_RECIPIENT,
    EMAIL_SEND_TIMES_BY_IP,
    EMAIL_SEND_TIMES_BY_RECIPIENT,
    EMAIL_SEND_WINDOW_SECONDS,
    EmailMessage,
    GROUP_DATA_LOCK,
    LEGACY_SCHEDULES_FILE,
    RESEND_API_KEY,
    RESEND_FROM_EMAIL,
    SMTP_FROM_EMAIL,
    SMTP_FROM_NAME,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_USERNAME,
    SMTP_USE_SSL,
    datetime,
    formataddr,
    hmac,
    json,
    re,
    smtplib,
    ssl,
    time,
    urllib,
    urlsplit,
)


def email_is_configured():
    if RESEND_API_KEY and EMAIL_PATTERN.fullmatch(RESEND_FROM_EMAIL):
        return True
    return bool(
        SMTP_HOST
        and 1 <= SMTP_PORT <= 65535
        and EMAIL_PATTERN.fullmatch(SMTP_FROM_EMAIL)
        and "\r" not in SMTP_FROM_NAME
        and "\n" not in SMTP_FROM_NAME
        and SMTP_USERNAME
        and SMTP_PASSWORD
    )


def get_email_provider():
    if RESEND_API_KEY and EMAIL_PATTERN.fullmatch(RESEND_FROM_EMAIL):
        return "Resend"
    if email_is_configured():
        return "SMTP"
    return ""


def request_is_same_origin(handler):
    origin = handler.headers.get("Origin", "")
    parsed_origin = urlsplit(origin)
    if parsed_origin.scheme not in ("http", "https") or not parsed_origin.netloc:
        return False
    return hmac.compare_digest(
        parsed_origin.netloc.lower(),
        handler.headers.get("Host", "").lower(),
    )


def allow_email_send(client_ip, email, now=None):
    current_time = time.time() if now is None else now
    cutoff = current_time - EMAIL_SEND_WINDOW_SECONDS
    with EMAIL_RATE_LOCK:
        for key, limit, buckets in (
            (client_ip, EMAIL_SEND_LIMIT_PER_IP, EMAIL_SEND_TIMES_BY_IP),
            (email.lower(), EMAIL_SEND_LIMIT_PER_RECIPIENT, EMAIL_SEND_TIMES_BY_RECIPIENT),
        ):
            expired_keys = [
                bucket_key
                for bucket_key, timestamps in buckets.items()
                if not timestamps or timestamps[-1] <= cutoff
            ]
            for bucket_key in expired_keys:
                del buckets[bucket_key]
            timestamps = buckets[key]
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if len(timestamps) >= limit:
                return False
        EMAIL_SEND_TIMES_BY_IP[client_ip].append(current_time)
        EMAIL_SEND_TIMES_BY_RECIPIENT[email.lower()].append(current_time)
    return True


def format_verification_email(name, code):
    now = datetime.now().astimezone()
    weekday = VIETNAMESE_WEEKDAYS[now.weekday()] if "VIETNAMESE_WEEKDAYS" in globals() else (
        "Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"
    )[now.weekday()]
    date_text = now.strftime("%d/%m/%Y")
    body = (
        "Gửi %s,\n\n"
        "Hệ thống xin gửi mã xác minh để hoàn tất yêu cầu đăng nhập vào tài khoản Quản lý bài tập nhóm của bạn.\n\n"
        "📅 Ngày: %s, %s\n"
        "🔐 Mã xác minh (PIN): %s\n"
        "⚠️ Lưu ý bảo mật:\n"
        "  • Thời hạn: Mã này chỉ có hiệu lực trong vòng 5 phút kể từ thời điểm hệ thống gửi thông báo.\n"
        "  • Bảo mật: Tuyệt đối không chia sẻ mã xác minh này cho bất kỳ ai để đảm bảo an toàn cho tài khoản của bạn.\n\n"
        "Nếu bạn không thực hiện yêu cầu đăng nhập này, vui lòng bỏ qua email hoặc kiểm tra lại trạng thái bảo mật tài khoản.\n\n"
        "Trân trọng,\n"
        "Hệ thống Quản lý bài tập nhóm"
    ) % (name, weekday, date_text, code)
    return "Mã xác minh đăng nhập — Quản lý bài tập nhóm", body


def notify_submission_saved(task, submitter_name, submitter_email, submission_type, submission, deadline_at=None):
    if not email_is_configured():
        return False, "Máy chủ chưa cấu hình dịch vụ gửi email."

    owner_email = str(task.get("ownerEmail", "")).strip().lower()
    if not owner_email:
        with GROUP_DATA_LOCK:
            owner_member = next((
                item for item in read_group_data().get("members", [])
                if isinstance(item, dict)
                and str(item.get("name", "")).casefold() == str(task.get("owner", "")).casefold()
            ), None)
        owner_email = str(owner_member.get("email", "")).strip().lower() if owner_member else ""
    if not EMAIL_PATTERN.fullmatch(owner_email):
        return False, "Người quản lý công việc chưa có email hợp lệ."

    submitted_at = submission.get("submitted_at") if isinstance(submission, dict) else None
    submitted_datetime = None
    if submitted_at:
        try:
            submitted_datetime = datetime.fromisoformat(str(submitted_at).replace("Z", "+00:00"))
        except ValueError:
            submitted_datetime = datetime.now().astimezone()
    if submitted_datetime is None:
        submitted_datetime = datetime.now().astimezone()

    is_late = submission.get("late") is True if isinstance(submission, dict) else False
    submitter_label = str(submitter_name or "Người nộp").strip() or "Người nộp"
    owner_name = str(task.get("owner", "Người quản lý / Trưởng nhóm")).strip() or "Người quản lý / Trưởng nhóm"
    task_name = str(task.get("name", "Công việc")).strip() or "Công việc"
    weekday_names = (
        "Thứ Hai",
        "Thứ Ba",
        "Thứ Tư",
        "Thứ Năm",
        "Thứ Sáu",
        "Thứ Bảy",
        "Chủ Nhật",
    )
    date_label = "%s, %02d/%02d/%04d" % (
        weekday_names[submitted_datetime.weekday()],
        submitted_datetime.day,
        submitted_datetime.month,
        submitted_datetime.year,
    )

    title = "[Bài tập nhóm] %s đã nộp bài - %s" % (submitter_label, task_name)
    body = "\n".join([
        "Gửi %s," % owner_name,
        "",
        "Hệ thống xin thông báo có thành viên vừa hoàn thành và nộp bài tập nhóm trên hệ thống.",
        "",
        "Ngày: %s" % date_label,
        "",
        "Người nộp: %s" % submitter_label,
        "",
        "Hạng mục: %s" % task_name,
        "",
        "Chi tiết trạng thái:",
        "- Tình trạng: Đã nộp bài.",
        "- Ghi chú: %s đã nộp bài cho bạn. Vui lòng truy cập hệ thống để kiểm tra (check) và đánh giá nội dung." % submitter_label,
        "",
        "Nếu cần yêu cầu chỉnh sửa hoặc phản hồi lại cho thành viên, bạn có thể thao tác trực tiếp trên trang quản lý dự án.",
        "",
        "Trân trọng,",
        "",
        "Hệ thống Quản lý bài tập nhóm",
    ])
    assignment_url = make_assignment_url(task)
    if assignment_url:
        body += "\n\nLink công việc: %s" % assignment_url

    try:
        send_email(
            owner_email,
            title,
            body,
            project_id=task.get("projectId"),
        )
        return True, None
    except RuntimeError as error:
        return False, str(error)


def get_project_class_code(project_id=None):
    with GROUP_DATA_LOCK:
        group_data = read_group_data()
        selected_project_id = str(
            project_id or group_data.get("active_project_id", "")
        ).strip()
        project = next((
            item for item in group_data.get("projects", [])
            if isinstance(item, dict)
            and str(item.get("id", "")) == selected_project_id
        ), None)
        if not project:
            raise RuntimeError("Không tìm thấy mã lớp của dự án.")
        class_code = str(project.get("pin", "")).strip()
    if not re.fullmatch(r"[0-9]{6}", class_code):
        raise RuntimeError("Mã lớp của dự án chưa được cấu hình hợp lệ.")
    return class_code


def add_class_code_to_email(body, project_id=None):
    if re.search(r"^Mã lớp(?: \(PIN nhóm\))?:", body, re.MULTILINE):
        return body
    return "%s\n\nMã lớp (PIN nhóm): %s\n" % (
        body.rstrip(),
        get_project_class_code(project_id),
    )


def send_email(email, title, body, project_id=None, include_class_code=True):
    if not email_is_configured():
        raise RuntimeError("Máy chủ chưa cấu hình dịch vụ gửi email.")
    if include_class_code:
        body = add_class_code_to_email(body, project_id)
    if RESEND_API_KEY and EMAIL_PATTERN.fullmatch(RESEND_FROM_EMAIL):
        payload = json.dumps({
            "from": "%s <%s>" % (SMTP_FROM_NAME, RESEND_FROM_EMAIL),
            "to": [email],
            "subject": title,
            "text": body,
        }).encode("utf-8")
        request = urllib.request.Request(
            "https://api.resend.com/emails",
            data=payload,
            headers={
                "Authorization": "Bearer " + RESEND_API_KEY,
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                result = json.loads(response.read().decode("utf-8"))
            if not isinstance(result, dict) or not result.get("id"):
                raise RuntimeError("Dịch vụ email không xác nhận đã nhận thư.")
            return True
        except urllib.error.HTTPError as error:
            print("Resend từ chối email tới %s với HTTP %s." % (email, error.code))
            raise RuntimeError(
                "Dịch vụ email từ chối thư (HTTP %s)." % error.code
            ) from error
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            print("Resend trả về phản hồi không hợp lệ khi gửi tới %s." % email)
            raise RuntimeError("Dịch vụ email trả về phản hồi không hợp lệ.") from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            print("Không kết nối được Resend khi gửi tới %s: %s" % (email, error))
            raise RuntimeError("Không kết nối được dịch vụ gửi email.") from error

    message = EmailMessage()
    message["From"] = formataddr((SMTP_FROM_NAME, SMTP_FROM_EMAIL))
    message["To"] = email
    message["Subject"] = title
    message.set_content(body)
    try:
        if SMTP_USE_SSL:
            with smtplib.SMTP_SSL(
                SMTP_HOST,
                SMTP_PORT,
                timeout=20,
                context=ssl.create_default_context(),
            ) as smtp:
                smtp.login(SMTP_USERNAME, SMTP_PASSWORD)
                smtp.send_message(message)
        else:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as smtp:
                smtp.ehlo()
                smtp.starttls(context=ssl.create_default_context())
                smtp.ehlo()
                smtp.login(SMTP_USERNAME, SMTP_PASSWORD)
                smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as error:
        print("Không gửi được email tới %s: %s" % (email, error))
        raise RuntimeError("Máy chủ email từ chối hoặc không gửi được thư.") from error
    return True


def read_email_schedules():
    if EMAIL_SCHEDULES_FILE.exists():
        return read_json_file(EMAIL_SCHEDULES_FILE, [])
    return read_json_file(LEGACY_SCHEDULES_FILE, [])


def mark_email_reminder_sent(task_id, deadline_at, key, project_id=None):
    with EMAIL_SCHEDULE_LOCK:
        schedules = read_email_schedules()
        for schedule in schedules:
            if (
                schedule.get("id") == task_id
                and schedule.get("deadline_at") == deadline_at
                and (
                    project_id is None
                    or str(schedule.get("project_id", "")) == str(project_id)
                )
            ):
                sent = schedule.setdefault("sent", [])
                if key not in sent:
                    sent.append(key)
        write_json_file(EMAIL_SCHEDULES_FILE, schedules)

VIETNAMESE_WEEKDAYS = (
    "Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm",
    "Thứ Sáu", "Thứ Bảy", "Chủ Nhật",
)


def format_deadline_email(owner, task_name, deadline_at, overdue=False):
    if deadline_at.tzinfo is None:
        deadline_at = deadline_at.astimezone()
    weekday = VIETNAMESE_WEEKDAYS[deadline_at.weekday()]
    date_text = deadline_at.strftime("%d/%m/%Y")
    if overdue:
        status = "🔴 Đã quá hạn"
        note = (
            "%s được phân công cho bạn hiện đã đến hạn nhưng hệ thống "
            "vẫn chưa ghi nhận bài nộp đúng thời gian quy định."
        ) % task_name
    else:
        status = "🟡 Sắp đến hạn"
        note = (
            "%s được phân công cho bạn đang gần đến hạn. Vui lòng hoàn thành "
            "và nộp bài đúng thời gian quy định."
        ) % task_name
    body = (
        "Gửi %s,\n\n"
        "Hệ thống xin thông báo về tình trạng nộp bài tập nhóm gần đây của bạn.\n\n"
        "📅 Ngày: %s, %s\n"
        "📚 Hạng mục: %s\n"
        "⚠️ Chi tiết trạng thái:\n"
        "  • Tình trạng: %s.\n"
        "  • Ghi chú: %s\n\n"
        "Nếu bạn đã hoàn thành hoặc cần hỗ trợ thêm về tiến độ, vui lòng liên hệ "
        "trực tiếp với nhóm trưởng để cập nhật kịp thời.\n\n"
        "Trân trọng,\n"
        "Hệ thống Quản lý bài tập nhóm"
    ) % (owner, weekday, date_text, task_name, status, note)
    title = (
        "[QUÁ HẠN] " if overdue else "[SẮP ĐẾN HẠN] "
    ) + task_name
    return title, body


def run_notification_scheduler():
    while True:
        time.sleep(30)
        if not email_is_configured():
            continue
        now = datetime.now().astimezone()
        with EMAIL_SCHEDULE_LOCK:
            schedules = read_email_schedules()
            due_notifications = []
            for schedule in schedules:
                if not isinstance(schedule, dict) or schedule.get("completed"):
                    continue
                email = str(schedule.get("email", "")).lower()
                if not EMAIL_PATTERN.fullmatch(email):
                    continue
                try:
                    deadline_text = str(schedule["deadline_at"])
                    if deadline_text.endswith("Z"):
                        deadline_text = deadline_text[:-1] + "+00:00"
                    deadline_at = datetime.fromisoformat(deadline_text)
                except (KeyError, TypeError, ValueError):
                    continue
                sent = schedule.setdefault("sent", [])
                if not isinstance(sent, list):
                    sent = schedule["sent"] = []
                reminder_key = schedule.get("id", "") + ":" + schedule.get("deadline_at", "")
                if schedule.get("has_on_time_submission"):
                    continue
                for event, trigger_at, overdue in (
                    ("tomorrow", deadline_at.timestamp() - 24 * 60 * 60, False),
                    ("overdue", deadline_at.timestamp() + 60, True),
                ):
                    key = reminder_key + ":" + event
                    if event == "tomorrow" and now.timestamp() >= deadline_at.timestamp():
                        continue
                    if key + ":email" not in sent and now.timestamp() >= trigger_at:
                        title, body = format_deadline_email(
                            schedule.get("owner", "Thành viên"),
                            schedule.get("task_name", "Công việc"),
                            deadline_at,
                            overdue,
                        )
                        due_notifications.append((
                            email,
                            title,
                            body,
                            schedule["id"],
                            schedule["deadline_at"],
                            key,
                            schedule.get("project_id"),
                        ))
        for email, title, body, task_id, deadline_at, key, project_id in due_notifications:
            try:
                assignment_url = get_task_assignment_url(task_id, project_id)
                if assignment_url:
                    body += "\n\nLink công việc: %s" % assignment_url
                send_email(
                    email,
                    title,
                    body,
                    project_id=project_id,
                )
                mark_email_reminder_sent(
                    task_id,
                    deadline_at,
                    key + ":email",
                    project_id,
                )
            except RuntimeError as error:
                print("Không gửi được email nhắc tới %s: %s" % (email, error))

__all__ = [
    'VIETNAMESE_WEEKDAYS',
    'add_class_code_to_email',
    'allow_email_send',
    'email_is_configured',
    'format_deadline_email',
    'format_verification_email',
    'get_email_provider',
    'get_project_class_code',
    'mark_email_reminder_sent',
    'notify_submission_saved',
    'read_email_schedules',
    'request_is_same_origin',
    'run_notification_scheduler',
    'send_email',
]
