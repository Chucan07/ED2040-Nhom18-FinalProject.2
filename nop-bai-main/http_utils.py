from server_settings import (
    json,
)


def send_json(handler, status, value):
    body = json.dumps(value, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def read_request_json(handler, limit=256 * 1024):
    try:
        content_length = int(handler.headers.get("Content-Length", "0"))
    except ValueError as error:
        raise ValueError("Kích thước dữ liệu không hợp lệ.") from error
    if content_length <= 0 or content_length > limit:
        raise ValueError("Dữ liệu yêu cầu vượt quá giới hạn.")
    try:
        payload = json.loads(handler.rfile.read(content_length).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Dữ liệu JSON không hợp lệ.") from error
    if not isinstance(payload, dict):
        raise ValueError("Dữ liệu yêu cầu phải là một đối tượng JSON.")
    return payload

__all__ = [
    'read_request_json',
    'send_json',
]
