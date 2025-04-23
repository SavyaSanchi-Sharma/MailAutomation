import os
import os.path
import base64
import time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

import gspread
from dotenv import load_dotenv

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import google.auth.exceptions # Keep for potential credential errors


# --- Configuration ---
load_dotenv('project.env')

# Scopes define the permissions the user will grant.
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets", # For reading/writing the sheet
    "https://www.googleapis.com/auth/gmail.send"    # For sending email
]

# Path to the downloaded OAuth 2.0 client secrets file.
CLIENT_SECRET_FILE = os.getenv('OAUTH_CLIENT_SECRET_FILE')
# File to store the user's authentication tokens after the first authorization.
TOKEN_FILE = 'token.json'

SHEET_ID = os.getenv('SHEET_ID')
SHEET_NAME = os.getenv('SHEET_NAME')

if not CLIENT_SECRET_FILE:
    raise ValueError("OAUTH_CLIENT_SECRET_FILE environment variable not set.")
if not SHEET_ID or not SHEET_NAME:
     raise ValueError("SHEET_ID or SHEET_NAME environment variable not set.")


def authenticate_user():
    """
    Performs OAuth 2.0 flow for user authentication.
    Stores/retrieves credentials from token.json.
    """
    creds = None
    # Load existing tokens if available
    if os.path.exists(TOKEN_FILE):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
        except Exception as e:
             print(f"Error loading token file ({TOKEN_FILE}): {e}. Will attempt re-authentication.")
             creds = None # Force re-auth if token file is corrupt

    # If no valid credentials, initiate the OAuth flow
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print("Credentials expired, attempting refresh...")
            try:
                creds.refresh(Request())
                print("Credentials refreshed successfully.")
            except google.auth.exceptions.RefreshError as e:
                print(f"Error refreshing token: {e}. User interaction required for re-authentication.")
                creds = None # Indicate refresh failed
                # Delete the potentially problematic token file
                if os.path.exists(TOKEN_FILE):
                    try:
                        os.remove(TOKEN_FILE)
                        print(f"Removed invalid token file: {TOKEN_FILE}")
                    except OSError as rm_err:
                        print(f"Error removing token file: {rm_err}")
            except Exception as e:
                 print(f"Unexpected error during token refresh: {e}")
                 creds = None

        # If still no valid creds (or refresh failed), start the flow
        if not creds or not creds.valid:
            print("No valid credentials found, starting authentication flow...")
            if not os.path.exists(CLIENT_SECRET_FILE):
                 raise FileNotFoundError(
                     f"OAuth Client Secret file not found at: {CLIENT_SECRET_FILE}. "
                     "Download it from Google Cloud Console (Credentials -> OAuth 2.0 Client IDs)."
                 )
            try:
                flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
                # run_local_server opens a browser tab for auth.
                # Use run_console() if running in an environment without a browser.
                creds = flow.run_local_server(port=0)
                print("Authentication successful!")
            except Exception as e:
                print(f"Error during authentication flow: {e}")
                return None # Authentication failed

        # Save the credentials for the next run
        try:
            with open(TOKEN_FILE, 'w') as token:
                token.write(creds.to_json())
            print(f"Credentials saved to {TOKEN_FILE} for future use.")
        except IOError as e:
            print(f"Error saving token file: {e}")

    # Check one last time if we ended up with valid credentials
    if not creds or not creds.valid:
         print("Could not obtain valid user credentials.")
         return None

    return creds


def SendEmail(service, to_MailID, subject, message):
    """
    Creates and sends an email message using the authenticated Gmail service.
    Args:
        service: Authorized Gmail API service instance.
        to_MailID: Email address of the recipient.
        subject: Subject line of the email.
        message: Body text of the email.
    Returns:
        True if email sent successfully, False otherwise.
    """
    msg = MIMEMultipart()
    # The 'From' address is implicitly the one authenticated via OAuth
    msg['To'] = to_MailID
    msg['Subject'] = subject
    msg.attach(MIMEText(message, 'plain', 'utf-8')) # Specify encoding

    try:
        raw_message_bytes = msg.as_bytes()
        encoded_message = base64.urlsafe_b64encode(raw_message_bytes).decode()
        body = {'raw': encoded_message}

        # userId='me' refers to the currently authenticated user
        message_sent = service.users().messages().send(userId='me', body=body).execute()
        # print(f"Message sent. ID: {message_sent['id']}") # Optional: Log message ID
        return True

    except HttpError as error:
        # Specific handling for common errors if needed
        print(f"Failed to send email to {to_MailID} due to HttpError: {error.status_code} {error.reason}")
        # print(f"Details: {error.content}") # Can be verbose, enable for deep debugging
        return False
    except Exception as e:
        print(f"An unexpected error occurred sending email to {to_MailID}: {e}")
        return False


def main():
    """Main execution function."""
    print("Starting script...")
    user_creds = None
    gmail_service = None
    gspread_client = None

    # --- 1. Authenticate User ---
    try:
        user_creds = authenticate_user()
        if not user_creds:
            print("Authentication failed. Exiting.")
            return # Exit if authentication fails
    except FileNotFoundError as e:
         print(f"Error: {e}")
         print("Make sure OAUTH_CLIENT_SECRET_FILE in .env points to the correct file.")
         return
    except Exception as e:
         print(f"An unexpected error occurred during authentication setup: {e}")
         return


    # --- 2. Build API Services ---
    try:
        print("Building API services...")
        gmail_service = build('gmail', 'v1', credentials=user_creds)
        # Authorize gspread using the same user credentials
        gspread_client = gspread.authorize(user_creds)
        print("API services built successfully.")
    except Exception as e:
        print(f"Error building API services: {e}")
        return


    # --- 3. Access Spreadsheet ---
    try:
        print(f"Accessing Spreadsheet: ID={SHEET_ID}, Name={SHEET_NAME}")
        sheet = gspread_client.open_by_key(SHEET_ID).worksheet(SHEET_NAME)
        data = sheet.get_all_values()
        if not data:
            print("Spreadsheet is empty or could not be read.")
            return
        headers = data[0]
        print("Spreadsheet data loaded.")
    except gspread.exceptions.APIError as e:
        print(f"Error accessing spreadsheet via gspread API: {e}")
        return
    except Exception as e:
        print(f"An unexpected error occurred accessing the sheet: {e}")
        return


    # --- 4. Process Data and Send Emails ---
    try:
        emailIndex = headers.index("Email ID")
        subjectIndex = headers.index("Subject")
        bodyIndex = headers.index("Body")
        statusIndex = headers.index("Status")
    except ValueError as e:
        print(f"Error: Required column header not found in spreadsheet: {e}")
        print(f"Make sure columns 'Email ID', 'Subject', 'Body', 'Status' exist.")
        return

    print("Starting email sending process...")
    emails_attempted = 0
    emails_sent = 0
    emails_failed = 0
    rows_processed = 0

    for i, row in enumerate(data[1:], start=2): # Start from row 2 (index 1 in data)
        rows_processed += 1
        # Basic row validation
        if len(row) <= max(emailIndex, subjectIndex, bodyIndex, statusIndex):
            print(f"WARN: Row {i} is shorter than expected (has {len(row)} columns), skipping.")
            continue

        to_MailID = row[emailIndex].strip()
        subject = row[subjectIndex].strip()
        message = row[bodyIndex].strip()
        # Handle potential IndexError if Status column doesn't exist for this row
        try:
            current_status = row[statusIndex].strip().lower()
        except IndexError:
             current_status = "" # Assume not sent if status column is missing data for row
             print(f"WARN: Row {i} missing data in Status column.")


        if not to_MailID:
            print(f"WARN: Row {i} has no email address, skipping.")
            continue
        if not subject and not message:
             print(f"WARN: Row {i} has no subject or body, skipping.")
             continue


        if current_status != "sent":
            print(f"Attempting Row {i}: Send email to {to_MailID}...")
            emails_attempted += 1
            success = SendEmail(gmail_service, to_MailID, subject, message)

            if success:
                emails_sent += 1
                print(f" -> Success: Email sent to {to_MailID}")
                # Update spreadsheet status
                try:
                    sheet.update_cell(i, statusIndex + 1, "Sent")
                except gspread.exceptions.APIError as e:
                    print(f"WARN: Failed to update sheet status for row {i}: {e}")
                time.sleep(1.5) # Be respectful of API rate limits
            else:
                emails_failed += 1
                print(f" -> Failed: Email not sent to {to_MailID}")
                # Optionally update status to "Failed"
                try:
                    sheet.update_cell(i, statusIndex + 1, "Failed")
                except gspread.exceptions.APIError as e:
                    print(f"WARN: Failed to update sheet status for row {i} after send error: {e}")
                time.sleep(0.5) # Shorter delay on failure
        else:
            print(f"Skipping Row {i}: Already marked as 'Sent' for {to_MailID}.")

    print("\n--- Email Sending Summary ---")
    print(f"Rows Processed:       {rows_processed}")
    print(f"Emails Attempted:     {emails_attempted}")
    print(f"Emails Sent:          {emails_sent}")
    print(f"Emails Failed:        {emails_failed}")
    print("-----------------------------")
    print("Script finished.")


if __name__ == '__main__':
    main()