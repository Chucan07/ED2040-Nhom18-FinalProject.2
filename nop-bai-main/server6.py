"""HTTP server entrypoint and compatibility exports for the split modules."""

from server_settings import *
from server_data import (
    allow_group_pin_attempt,
    clear_group_pin_attempts,
    create_group_pin,
    create_unique_group_pin,
    get_project_creator_name,
    get_session_user,
    get_shared_assignment,
    get_task_assignment_url,
    has_task_access,
    is_creator,
    is_loopback_request,
    make_assignment_url,
    migrate_projects,
    read_group_data,
    read_json_file,
    user_can_access_task,
    write_group_data,
    write_json_file,
)
from server_email import (
    VIETNAMESE_WEEKDAYS,
    add_class_code_to_email,
    allow_email_send,
    email_is_configured,
    format_deadline_email,
    format_verification_email,
    get_email_provider,
    get_project_class_code,
    mark_email_reminder_sent,
    notify_submission_saved,
    read_email_schedules,
    request_is_same_origin,
    run_notification_scheduler,
    send_email,
)
from server_storage import (
    clear_roster_files,
    get_pending_marker,
    get_roster_file_path,
    get_roster_files,
    get_roster_upload_root,
    get_roster_upload_root_for_project,
    get_storage_directory,
    get_submissions,
    parse_deadline,
    remove_roster_file,
    remove_task_uploads,
    save_roster_file,
    store_roster_file,
    verify_member_update,
)
from http_utils import (
    read_request_json,
    send_json,
)
from legacy_projects import (
    create_project,
    delete_project,
    logout,
    open_project,
)
from roster_parser import (
    normalize_roster_rows as normalize_roster_rows,
    parse_xlsx_roster as parse_xlsx_roster,
    column_index_from_reference as column_index_from_reference,
    roster_header_type as roster_header_type,
    roster_from_xlsx as roster_from_xlsx,
    roster_from_csv as roster_from_csv,
    roster_from_docx as roster_from_docx,
)


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "BaiTapNhomLocal/1.0"

    def log_message(self, format_string, *args):
        print("%s - %s" % (self.address_string(), format_string % args))

    def do_GET(self):
        from api_get import handle_request
        return handle_request(self)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/auth/") or path.startswith("/api/creators/") or path in (
            "/api/group/data",
            "/api/assignment",
            "/api/roster/import",
            "/api/projects",
            "/api/projects/select",
        ):
            if not request_is_same_origin(self):
                send_json(self, 403, {"error": "Chỉ nhận yêu cầu từ trang web này."})
                return

        if path in ("/api/projects", "/api/projects/select"):
            from api_projects import handle_post
        elif path in (
            "/api/auth/join", "/api/auth/change-pin", "/api/auth/request-code",
            "/api/auth/verify-code", "/api/auth/logout",
            "/api/creators/request", "/api/creators/approve",
        ):
            from api_auth import handle_post
        elif path in ("/api/group/data", "/api/assignment"):
            from api_groups import handle_post
        elif path == "/api/roster/import":
            from api_roster import handle_post
        elif path in ("/api/notifications/send", "/api/notifications/schedules"):
            from api_notifications import handle_post
        else:
            from api_upload import handle_post
        return handle_post(self, path)

    def do_DELETE(self):
        from api_delete import handle_request
        return handle_request(self)

    def do_PUT(self):
        from api_put import handle_request
        return handle_request(self)


def main():
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    address = (
        os.environ.get("HOST", "127.0.0.1"),
        int(os.environ.get("PORT", "8000")),
    )
    server = ThreadingHTTPServer(address, RequestHandler)
    print("Web group task management is running on port %s" % address[1])
    print("Submission directory: %s" % UPLOAD_ROOT)
    if email_is_configured():
        print("Email service is ready via %s." % get_email_provider())
        threading.Thread(target=run_notification_scheduler, daemon=True).start()
    else:
        print("Email is disabled: configure Resend API or SMTP.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nĐang dừng máy chủ.")
    finally:
        server.server_close()

if __name__ == "__main__":
    import sys

    sys.modules["server6"] = sys.modules[__name__]
    main()
