# MailAutomation

MailAutomation sends emails with Gmail from approved rows in a Google Sheet. Each row can include a local résumé attachment.

## Setup

From the project directory, install the Python dependencies.

```bash
python -m pip install -r requirements.txt
```

Use a Google Cloud desktop OAuth client with the Gmail and Google Sheets APIs enabled. Put its JSON file path and your sheet settings in `.env`.

```dotenv
OAUTH_CLIENT_SECRET_FILE=Credentials.json
SHEET_ID=your_spreadsheet_id
SHEET_NAME="Application Tracker"
```

`SHEET_ID` is the part of the spreadsheet URL between `/d/` and `/edit`. `SHEET_NAME` is the tab name. Run the script from the project directory so it can find `.env` and `Credentials.json`.

Keep the env file, OAuth client JSON, and generated `tokens.json` out of Git.

## Prepare the sheet

| Header | Value |
| --- | --- |
| Email ID | Recipient email address |
| Subject | Email subject |
| Body | Email message |
| Attachment Local Path | Absolute path to a file on the machine running the script, such as `/home/you/Documents/Resume.pdf` |
| Status | Set to `Approved` when the row is ready to send |
| Sent On | UTC timestamp written after Gmail accepts the message |

Use an absolute path to a résumé on the machine running the script. The script requires Editor access to update the status column.

## Send approved emails

This command sends real email. To test it, use your own email address and mark only that row `Approved`.

```bash
python automation.py
```

The script changes each approved row to `Sending` before contacting Gmail. After Gmail accepts the message, it writes `Sent` and the `Sent On` timestamp together. If a row stays at `Sending`, check your Gmail Sent folder before changing it back to `Approved`.

## Run the unit test

The unit test uses a mocked Gmail client to check the attachment.

```bash
python -m unittest -v test.py
```
