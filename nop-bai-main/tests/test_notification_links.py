import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server6


class NotificationLinkTests(unittest.TestCase):
    def setUp(self):
        self.task = {
            "id": "task_123",
            "shareToken": "A" * 43,
            "name": "Bài tập",
            "owner": "Thành viên",
            "ownerEmail": "member@example.com",
            "projectId": "project_1",
        }

    def test_assignment_url_uses_public_https_origin(self):
        link = server6.make_assignment_url(
            self.task,
            "https://group.example/",
        )

        self.assertEqual(
            link,
            "https://group.example/#assignment=task_123&token=" + "A" * 43,
        )

    def test_assignment_url_requires_a_valid_share_token(self):
        task = {**self.task, "shareToken": "invalid"}

        self.assertEqual(
            server6.make_assignment_url(task, "https://group.example"),
            "",
        )

    def test_assignment_url_rejects_non_https_public_origins(self):
        with self.assertRaises(RuntimeError):
            server6.make_assignment_url(self.task, "http://group.example")

    def test_reminder_link_is_resolved_for_the_matching_project(self):
        with patch.object(server6, "PUBLIC_BASE_URL", "https://group.example"), \
                patch.object(
                    server6,
                    "read_group_data",
                    return_value={"tasks": [self.task]},
                ):
            link = server6.get_task_assignment_url("task_123", "project_1")

        self.assertTrue(link.startswith("https://group.example/#assignment=task_123&token="))

    def test_submission_email_includes_assignment_link_when_configured(self):
        link = "https://group.example/#assignment=task_123&token=" + "A" * 43
        with patch.object(server6, "PUBLIC_BASE_URL", "https://group.example"), \
                patch.object(server6, "email_is_configured", return_value=True), \
                patch.object(server6, "send_email") as send_email:
            sent, error = server6.notify_submission_saved(
                self.task,
                "Thành viên",
                "member@example.com",
                "file bài làm",
                {"submitted_at": "2026-12-16T10:00:00+07:00"},
            )

        self.assertTrue(sent)
        self.assertIsNone(error)
        self.assertIn("Link công việc: " + link, send_email.call_args.args[2])


class LoopbackRequestTests(unittest.TestCase):
    def test_unproxied_local_request_is_loopback(self):
        request = SimpleNamespace(
            headers={},
            client_address=("127.0.0.1", 8000),
        )

        self.assertTrue(server6.is_loopback_request(request))

    def test_forwarded_request_is_not_loopback(self):
        for header in (
            "Forwarded",
            "X-Forwarded-For",
            "X-Forwarded-Host",
            "X-Forwarded-Proto",
        ):
            request = SimpleNamespace(
                headers={header: "https://public.example"},
                client_address=("127.0.0.1", 8000),
            )
            with self.subTest(header=header):
                self.assertFalse(server6.is_loopback_request(request))


if __name__ == "__main__":
    unittest.main()
