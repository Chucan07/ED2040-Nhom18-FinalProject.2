from datetime import datetime
from datetime import time as datetime_time
from collections import defaultdict, deque
from email.message import EmailMessage
from email.utils import formataddr
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import secrets
import smtplib
import ssl
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from urllib.parse import quote, unquote, urlsplit
from validation import EMAIL_PATTERN


ROOT = Path(__file__).resolve().parent
UPLOAD_ROOT = ROOT / "nop_bai"
ROSTER_UPLOAD_ROOT = ROOT / "danh_sach_lop"
EMAIL_SCHEDULES_FILE = ROOT / "email_schedules.json"
GROUP_DATA_FILE = ROOT / "group_data.json"
EMAIL_CONFIG_FILE = Path.home() / ".config" / "bai_tap_nhom" / "email.json"
LEGACY_SCHEDULES_FILE = ROOT / "push_schedules.json"
MAX_UPLOAD_SIZE = 25 * 1024 * 1024
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
SAFE_ASSIGNMENT_TOKEN = re.compile(r"^[A-Za-z0-9_-]{40,60}$")
SAFE_STORED_NAME = re.compile(r"^lan-[0-9]{4}-[A-Za-z0-9._%\-]{1,220}$")
MAX_NOTIFICATION_TITLE_LENGTH = 200
MAX_NOTIFICATION_BODY_LENGTH = 4000
EMAIL_SCHEDULE_LOCK = threading.Lock()
EMAIL_RATE_LOCK = threading.Lock()
EMAIL_SEND_WINDOW_SECONDS = 60 * 60
EMAIL_SEND_LIMIT_PER_IP = 30
EMAIL_SEND_LIMIT_PER_RECIPIENT = 10
EMAIL_SEND_TIMES_BY_IP = defaultdict(deque)
EMAIL_SEND_TIMES_BY_RECIPIENT = defaultdict(deque)
GROUP_DATA_LOCK = threading.RLock()
AUTH_LOCK = threading.Lock()
AUTH_CODES = {}
AUTH_SESSIONS = {}
AUTH_CODE_TTL_SECONDS = 5 * 60
AUTH_SESSION_TTL_SECONDS = 7 * 24 * 60 * 60
AUTH_CODE_MAX_ATTEMPTS = 5
GROUP_PIN_ATTEMPT_LIMIT = 10
GROUP_PIN_ATTEMPT_WINDOW_SECONDS = 10 * 60
GROUP_PIN_ATTEMPT_LOCK = threading.Lock()
GROUP_PIN_ATTEMPTS = defaultdict(deque)
GROUP_PIN_CHALLENGES = {}
ROSTER_UPLOAD_LIMIT = 5 * 1024 * 1024
MAX_GROUP_DATA_SIZE = 4 * 1024 * 1024


def normalize_public_base_url(value):
    value = str(value or "").strip()
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
        parsed.port
        valid = (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and not parsed.username
            and not parsed.password
            and parsed.path in ("", "/")
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        valid = False
    if not valid:
        raise RuntimeError(
            "PUBLIC_BASE_URL phải là origin HTTPS, không chứa đường dẫn, query hoặc fragment."
        )
    return "https://" + parsed.netloc
PUBLIC_BASE_URL = normalize_public_base_url(os.environ.get("PUBLIC_BASE_URL", ""))


def read_private_email_config():
    try:
        with EMAIL_CONFIG_FILE.open("r", encoding="utf-8") as file_stream:
            config = json.load(file_stream)
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError("Không đọc được cấu hình email riêng tư.") from error
    if not isinstance(config, dict):
        raise RuntimeError("Cấu hình email riêng tư không hợp lệ.")
    return config
PRIVATE_EMAIL_CONFIG = read_private_email_config()
SMTP_HOST = os.environ.get(
    "SMTP_HOST",
    PRIVATE_EMAIL_CONFIG.get("SMTP_HOST", ""),
)
SMTP_PORT = int(os.environ.get(
    "SMTP_PORT",
    str(PRIVATE_EMAIL_CONFIG.get("SMTP_PORT", "587")),
))
SMTP_USERNAME = os.environ.get(
    "SMTP_USERNAME",
    PRIVATE_EMAIL_CONFIG.get("SMTP_USERNAME", ""),
)
SMTP_PASSWORD = os.environ.get(
    "SMTP_PASSWORD",
    PRIVATE_EMAIL_CONFIG.get("SMTP_PASSWORD", ""),
)
SMTP_FROM_EMAIL = os.environ.get(
    "SMTP_FROM_EMAIL",
    PRIVATE_EMAIL_CONFIG.get("SMTP_FROM_EMAIL", SMTP_USERNAME),
)
SMTP_FROM_NAME = os.environ.get(
    "SMTP_FROM_NAME",
    PRIVATE_EMAIL_CONFIG.get("SMTP_FROM_NAME", "Quản lý bài tập nhóm"),
)
SMTP_USE_SSL = os.environ.get(
    "SMTP_USE_SSL",
    str(PRIVATE_EMAIL_CONFIG.get("SMTP_USE_SSL", "")),
).lower() in ("1", "true", "yes")
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
RESEND_FROM_EMAIL = os.environ.get("RESEND_FROM_EMAIL", "")

__all__ = [
    'AUTH_CODES',
    'AUTH_CODE_MAX_ATTEMPTS',
    'AUTH_CODE_TTL_SECONDS',
    'AUTH_LOCK',
    'AUTH_SESSIONS',
    'AUTH_SESSION_TTL_SECONDS',
    'BaseHTTPRequestHandler',
    'EMAIL_CONFIG_FILE',
    'EMAIL_PATTERN',
    'EMAIL_RATE_LOCK',
    'EMAIL_SCHEDULES_FILE',
    'EMAIL_SCHEDULE_LOCK',
    'EMAIL_SEND_LIMIT_PER_IP',
    'EMAIL_SEND_LIMIT_PER_RECIPIENT',
    'EMAIL_SEND_TIMES_BY_IP',
    'EMAIL_SEND_TIMES_BY_RECIPIENT',
    'EMAIL_SEND_WINDOW_SECONDS',
    'EmailMessage',
    'GROUP_DATA_FILE',
    'GROUP_DATA_LOCK',
    'GROUP_PIN_ATTEMPTS',
    'GROUP_PIN_ATTEMPT_LIMIT',
    'GROUP_PIN_ATTEMPT_LOCK',
    'GROUP_PIN_ATTEMPT_WINDOW_SECONDS',
    'GROUP_PIN_CHALLENGES',
    'LEGACY_SCHEDULES_FILE',
    'MAX_GROUP_DATA_SIZE',
    'MAX_NOTIFICATION_BODY_LENGTH',
    'MAX_NOTIFICATION_TITLE_LENGTH',
    'MAX_UPLOAD_SIZE',
    'PRIVATE_EMAIL_CONFIG',
    'PUBLIC_BASE_URL',
    'Path',
    'RESEND_API_KEY',
    'RESEND_FROM_EMAIL',
    'ROOT',
    'ROSTER_UPLOAD_LIMIT',
    'ROSTER_UPLOAD_ROOT',
    'SAFE_ASSIGNMENT_TOKEN',
    'SAFE_ID',
    'SAFE_STORED_NAME',
    'SMTP_FROM_EMAIL',
    'SMTP_FROM_NAME',
    'SMTP_HOST',
    'SMTP_PASSWORD',
    'SMTP_PORT',
    'SMTP_USERNAME',
    'SMTP_USE_SSL',
    'ThreadingHTTPServer',
    'UPLOAD_ROOT',
    'datetime',
    'datetime_time',
    'defaultdict',
    'deque',
    'formataddr',
    'hmac',
    'ipaddress',
    'json',
    'normalize_public_base_url',
    'os',
    'quote',
    're',
    'read_private_email_config',
    'secrets',
    'sha256',
    'shutil',
    'smtplib',
    'ssl',
    'threading',
    'time',
    'unicodedata',
    'unquote',
    'urllib',
    'urlsplit',
]
