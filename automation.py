import os
import os.path
import base64
import time
import mimetypes
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
import gspread
from dotenv import load_dotenv

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import google.auth.exceptions

load_dotenv('project.env')

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/gmail.send"
]

CLIENT_SECRET_FILE = os.getenv('OAUTH_CLIENT_SECRET_FILE')
TOKEN_FILE = 'token.json'

SHEET_ID = os.getenv('SHEET_ID')
SHEET_NAME = os.getenv('SHEET_NAME')
ATTACHMENT_COLUMN_NAME = os.getenv('ATTACHMENT_COLUMN_NAME', 'Attachment Local Path')

if not CLIENT_SECRET_FILE:
    raise ValueError("OAUTH_CLIENT_SECRET_FILE environment variable not set.")
if not SHEET_ID or not SHEET_NAME:
    raise ValueError("SHEET_ID or SHEET_NAME environment variable not set.")


def authenticate_user():
    creds = None
    if os.path.exists(TOKEN_FILE):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
        except Exception as e:
            print(f"Error loading token file ({TOKEN_FILE}): {e}. Will attempt re-authentication.")
            creds = None

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                print("Credentials refreshed successfully.")
            except google.auth.exceptions.RefreshError as e:
                print(f"Error refreshing token: {e}. User interaction required for re-authentication.")
                creds = None
                if os.path.exists(TOKEN_FILE):
                    try:
                        os.remove(TOKEN_FILE)
                        print(f"Removed invalid token file: {TOKEN_FILE}")
                    except OSError as rm_err:
                        print(f"Error removing token file: {rm_err}")
            except Exception as e:
                print(f"Unexpected error during token refresh: {e}")
                creds = None

        if not creds or not creds.valid:
            if not os.path.exists(CLIENT_SECRET_FILE):
                raise FileNotFoundError(
                    f"OAuth Client Secret file not found at: {CLIENT_SECRET_FILE}. "
                    "Download it from Google Cloud Console (Credentials -> OAuth 2.0 Client IDs)."
                )
            try:
                flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
                creds = flow.run_local_server(port=0)
            except Exception as e:
                print(f"Error during authentication flow: {e}")
                return None

        try:
            with open(TOKEN_FILE, 'w') as token:
                token.write(creds.to_json())
        except IOError as e:
            print(f"Error saving token file: {e}")

    if not creds or not creds.valid:
        print("Could not obtain valid user credentials.")
        return None

    return creds


def SendEmail(service, to_MailID, subject, message, attachment_path=None):
    msg = MIMEMultipart()
    msg['To'] = to_MailID
    msg['Subject'] = subject
    message=message.lstrip()
    html_message = f"""
    <html>
        <body style="font-family: Arial, sans-serif;">
            <pre style="white-space: pre-wrap; font-family: inherit;">
{message}
            </pre>
        </body>
    </html>
    """# Attach the message as HTML to prevent wrapping
    part = MIMEText(html_message, 'html', 'utf-8')
    msg.attach(part)

    # --- Attachment Handling ---
    if attachment_path and os.path.exists(attachment_path):
        content_type, encoding = mimetypes.guess_type(attachment_path)
        if content_type is None or encoding is not None:
            content_type = 'application/octet-stream'
        main_type, sub_type = content_type.split('/', 1)
        try:
            with open(attachment_path, 'rb') as fp:
                if main_type == 'application':
                    part = MIMEApplication(fp.read(), _subtype=sub_type)
                else:
                    part = MIMEApplication(fp.read(), _subtype=sub_type)
            filename = os.path.basename(attachment_path)
            part.add_header('Content-Disposition', 'attachment', filename=filename)
            msg.attach(part)
        except FileNotFoundError:
            print(f"   WARN: Attachment file not found at: {attachment_path}. Sending without attachment.")
        except Exception as e:
            print(f"   ERROR: Failed to read or attach file {attachment_path}: {e}. Sending without attachment.")
    elif attachment_path:
        print(f"   WARN: Attachment file specified but not found: {attachment_path}. Sending without attachment.")

    try:
        raw_message_bytes = msg.as_bytes()
        encoded_message = base64.urlsafe_b64encode(raw_message_bytes).decode()
        body = {'raw': encoded_message}
        service.users().messages().send(userId='me', body=body).execute()
        return True
    except HttpError as error:
        print(f"Failed to send email to {to_MailID} due to HttpError: {error.status_code} {error.reason}")
        return False
    except Exception as e:
        print(f"An unexpected error occurred sending email to {to_MailID}: {e}")
        return False


def main():
    user_creds = None
    gmail_service = None
    gspread_client = None

    try:
        user_creds = authenticate_user()
        if not user_creds:
            return
    except FileNotFoundError as e:
        print(f"Error: {e}")
        return
    except Exception as e:
        print(f"An unexpected error occurred during authentication setup: {e}")
        return

    try:
        gmail_service = build('gmail', 'v1', credentials=user_creds)
        gspread_client = gspread.authorize(user_creds)
    except Exception as e:
        print(f"Error building API services: {e}")
        return

    try:
        sheet = gspread_client.open_by_key(SHEET_ID).worksheet(SHEET_NAME)
        data = sheet.get_all_values()
        if not data:
            return
        headers = data[0]
    except gspread.exceptions.APIError as e:
        print(f"Error accessing spreadsheet via gspread API: {e}")
        return
    except Exception as e:
        print(f"An unexpected error occurred accessing the sheet: {e}")
        return

    try:
        emailIndex = headers.index("Email ID")
        subjectIndex = headers.index("Subject")
        bodyIndex = headers.index("Body")
        statusIndex = headers.index("Status")
        attachmentIndex = headers.index(ATTACHMENT_COLUMN_NAME)
    except ValueError as e:
        print(f"Error: Required column header not found in spreadsheet: {e}")
        return

    emails_attempted = 0
    emails_sent = 0
    emails_failed = 0
    rows_processed = 0

    for i, row in enumerate(data[1:], start=2):
        rows_processed += 1
        if len(row) <= max(emailIndex, subjectIndex, bodyIndex, statusIndex):
            continue

        to_MailID = row[emailIndex].strip()
        subject = row[subjectIndex].strip()
        message = row[bodyIndex].strip()
        
        attachment_path = None
        try:
             path_from_sheet = row[attachmentIndex].strip()
             if path_from_sheet: # Only assign if not empty
                  attachment_path = path_from_sheet
        except IndexError:
             print(f"   INFO: Row {i} missing data in '{ATTACHMENT_COLUMN_NAME}' column.")

        try:
            current_status = row[statusIndex].strip().lower()
        except IndexError:
            current_status = ""

        if not to_MailID:
            continue
        if not subject and not message:
            continue

        if current_status != "sent":
            emails_attempted += 1
            success = SendEmail(gmail_service, to_MailID, subject, message,attachment_path)

            if success:
                emails_sent += 1
                try:
                    sheet.update_cell(i, statusIndex + 1, "Sent")
                except gspread.exceptions.APIError as e:
                    print(f"Failed to update sheet status for row {i}: {e}")
                time.sleep(1.5)
            else:
                emails_failed += 1
                try:
                    sheet.update_cell(i, statusIndex + 1, "Failed")
                except gspread.exceptions.APIError as e:
                    print(f"Failed to update sheet status for row {i} after send error: {e}")
                time.sleep(0.5)

    print(f"Rows Processed: {rows_processed}")
    print(f"Emails Attempted: {emails_attempted}")
    print(f"Emails Sent: {emails_sent}")
    print(f"Emails Failed: {emails_failed}")


if __name__ == '__main__':
    main()