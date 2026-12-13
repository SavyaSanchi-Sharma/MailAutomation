import base64
import unittest
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

with patch.dict(
    "os.environ",
    {
        "OAUTH_CLIENT_SECRET_FILE": "unused.json",
        "SHEET_ID": "unused",
        "SHEET_NAME": "unused",
    },
):
    import automation


class SendEmailTests(unittest.TestCase):
    def test_attaches_resume(self):
        gmail = Mock()
        send = gmail.users.return_value.messages.return_value.send
        send.return_value.execute.return_value = {"id": "test-message"}
        pdf_bytes = b"%PDF-1.4\nTest resume"

        with TemporaryDirectory() as directory:
            resume = Path(directory) / "Resume.pdf"
            resume.write_bytes(pdf_bytes)

            result = automation.send_email(
                gmail, "test@example.com", "Test subject", "Test body", resume
            )

        self.assertEqual(result, {"id": "test-message"})
        send.assert_called_once()
        raw = send.call_args.kwargs["body"]["raw"]
        message = BytesParser(policy=policy.default).parsebytes(
            base64.urlsafe_b64decode(raw)
        )
        attachments = list(message.iter_attachments())
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0].get_filename(), "Resume.pdf")
        self.assertEqual(attachments[0].get_content_type(), "application/pdf")
        self.assertEqual(attachments[0].get_payload(decode=True), pdf_bytes)

    def test_main_sends_only_approved_rows(self):
        sheet = Mock()
        sheet.row_values.return_value = [
            "Email ID", "Subject", "Body", "Attachment Local Path", "Status", "Sent On"
        ]
        sheet.get_all_records.return_value = [
            {
                "Email ID": "test@example.com",
                "Subject": "Test subject",
                "Body": "Test body",
                "Attachment Local Path": "",
                "Status": status,
                "Sent On": "",
            }
            for status in ("Draft", "Approved", "Sent")
        ]

        with (
            patch.object(automation, "authenticate"),
            patch.object(automation, "build") as build,
            patch.object(automation.gspread, "authorize") as authorize,
            patch.object(automation, "send_email") as send,
            patch.object(automation, "datetime") as send_clock,
        ):
            authorize.return_value.open_by_key.return_value.worksheet.return_value = sheet
            send_clock.now.return_value = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
            automation.main()

        send.assert_called_once_with(
            build.return_value, "test@example.com", "Test subject", "Test body", ""
        )
        sheet.update_cell.assert_called_once_with(3, 5, "Sending")
        sheet.batch_update.assert_called_once_with(
            [
                {"range": "E3", "values": [["Sent"]]},
                {"range": "F3", "values": [["2026-12-13T10:00:00+00:00"]]},
            ]
        )


if __name__ == "__main__":
    unittest.main()
