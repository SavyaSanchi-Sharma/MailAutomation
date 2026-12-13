import os
import base64
import mimetypes

from datetime import datetime, timezone
from pathlib import Path
from datetime import datetime
from email.message import EmailMessage

import gspread

from dotenv import load_dotenv
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

load_dotenv(".env")

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/gmail.send",
]

CLIENT_SECRET_FILE = os.environ["OAUTH_CLIENT_SECRET_FILE"]
TOKEN_FILE = Path("tokens.json")

SHEET_ID = os.environ["SHEET_ID"]
SHEET_NAME = os.environ["SHEET_NAME"]

def authenticate():
    creds = None

    if TOKEN_FILE.exists():
        try:
            creds = Credentials.from_authorized_user_file(
                str(TOKEN_FILE), SCOPES
            )
        except ValueError:
            print(f"Invalid OAuth token cache in {TOKEN_FILE}. Starting Google sign-in.")

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                CLIENT_SECRET_FILE, SCOPES
            )
            creds = flow.run_local_server(
                port=0,
                login_hint="savyasanchisharma.official@gmail.com"
            )

        TOKEN_FILE.write_text(creds.to_json())
        TOKEN_FILE.chmod(0o600)

    return creds

def send_email(service, recipient, subject, body, attachment=None):
    msg = EmailMessage()

    msg["To"] = recipient
    msg["Subject"] = subject

    msg.set_content(body)

    if attachment:
        path = Path(attachment).expanduser()

        mime_type = (
            mimetypes.guess_type(path.name)[0]
            or "application/octet-stream"
        )

        main_type, sub_type = mime_type.split("/", 1)

        msg.add_attachment(
            path.read_bytes(),
            maintype=main_type,
            subtype=sub_type,
            filename=path.name
        )

    raw = base64.urlsafe_b64encode(
        msg.as_bytes()
    ).decode()

    return service.users().messages().send(
        userId="me",
        body={"raw": raw}
    ).execute()

def main():
    creds = authenticate()

    service = build("gmail", "v1", credentials=creds)

    sheet = gspread.authorize(creds).open_by_key(
        SHEET_ID
    ).worksheet(SHEET_NAME)

    headers = sheet.row_values(1)
    required_headers = {
        "Email ID", "Subject", "Body", "Attachment Local Path", "Status", "Sent On"
    }
    missing_headers = required_headers.difference(headers)
    if missing_headers:
        raise ValueError(f"Missing sheet columns: {', '.join(sorted(missing_headers))}")

    status_column = headers.index("Status") + 1
    sent_on_column = headers.index("Sent On") + 1
    sent = 0
    for row_number, row in enumerate(sheet.get_all_records(), start=2):
        if str(row["Status"]).strip().casefold() != "approved":
            continue

        recipient = str(row["Email ID"]).strip()
        subject = str(row["Subject"]).strip()
        body = str(row["Body"]).strip()
        attachment = str(row["Attachment Local Path"]).strip()
        if not recipient or not (subject or body):
            print(f"Row {row_number} skipped. Add a recipient and a subject or body.")
            continue
        if attachment and not Path(attachment).expanduser().is_file():
            print(f"Row {row_number} skipped. The attachment path is not a local file.")
            continue

        sheet.update_cell(row_number, status_column, "Sending")
        try:
            send_email(service, recipient, subject, body, attachment)
        except Exception as error:
            print(f"Row {row_number} could not be confirmed sent: {error}")
            print("Check Gmail Sent before changing the row back to Approved.")
            continue
        sent_on = datetime.now(timezone.utc).isoformat(timespec="seconds")
        sheet.batch_update(
            [
                {
                    "range": gspread.utils.rowcol_to_a1(row_number, status_column),
                    "values": [["Sent"]],
                },
                {
                    "range": gspread.utils.rowcol_to_a1(row_number, sent_on_column),
                    "values": [[sent_on]],
                },
            ]
        )
        sent += 1

    print(f"Emails sent: {sent}")


if __name__ == "__main__":
    main()
