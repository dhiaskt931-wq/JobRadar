"""Send applications from the user's own Gmail account and read replies (Gmail API, OAuth).

The Google login file and the token are kept in data/gmail/, which git ignores. JobRadar
may send and read emails. It cannot change or delete any. inbox.py decides what is read.
"""
import base64
import json
import re
from contextlib import closing
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

import requests

import applications
import apply_routes
import database
from config import load_applicant, load_profile
from drafts import store

FOLDER = Path(__file__).parent / "data" / "gmail"
CLIENT, TOKEN = FOLDER / "client.json", FOLDER / "token.json"
SEND = "https://www.googleapis.com/auth/gmail.send"
READ = "https://www.googleapis.com/auth/gmail.readonly"
SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email", SEND, READ]
MESSAGES = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
SEND_URL = "https://gmail.googleapis.com/upload/gmail/v1/users/me/messages/send?uploadType=media"
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


class GmailError(Exception):
    """Nothing was sent. The message is shown to the user."""


class Uncertain(Exception):
    """The connection broke while sending, so the email may have been sent."""


# ---------------------------------------------------------------- connecting

def save_client(data):
    """Keep the file downloaded from Google Cloud, if it is the right one."""
    try:
        client = json.loads(data)
        right = all(client["installed"][name] for name in ("client_id", "client_secret", "auth_uri", "token_uri"))
        right = right and client["installed"]["token_uri"] == "https://oauth2.googleapis.com/token"
    except (ValueError, KeyError, TypeError):
        right = False
    if not right:
        raise GmailError("This is not the right file. It must be the JSON file of a client with the type "
                         "\"Desktop app\".")
    FOLDER.mkdir(parents=True, exist_ok=True)
    CLIENT.write_text(json.dumps(client), encoding="utf-8")


def connect(expected, wait=240):
    """Open Google's login page in the browser and keep the permission. Returns the address."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES)
        login = flow.run_local_server(port=0, timeout_seconds=wait, login_hint=expected, prompt="consent",
                                      authorization_prompt_message="",
                                      success_message="Gmail is connected. You can close this tab and go back to JobRadar.")
        if not {SEND, READ} <= set(login.granted_scopes or login.scopes or []):
            raise GmailError("A permission is missing. Please try again and tick all boxes.")
        answer = requests.get("https://openidconnect.googleapis.com/v1/userinfo", timeout=20,
                              headers={"Authorization": f"Bearer {login.token}"})
        answer.raise_for_status()
        address = answer.json()["email"]
    except GmailError:
        raise
    except Warning as error:  # the user removed a tick on Google's page
        raise GmailError("A permission is missing. Please try again and tick all boxes.") from error
    except Exception as error:  # timeout, "cancel" or no internet
        raise GmailError(f"The login was not finished ({type(error).__name__}). Please try again.") from error
    if address.lower() != expected.lower():
        raise GmailError(f"You logged in as {address}, but your CV says {expected}. Please choose that account.")
    TOKEN.write_text(json.dumps({"address": address, "login": json.loads(login.to_json())}), encoding="utf-8")
    return address


def connected():
    """The connected address, or ""."""
    try:
        return json.loads(TOKEN.read_text(encoding="utf-8"))["address"]
    except (OSError, ValueError, KeyError):
        return ""


def can_read():
    """False if Gmail was connected before JobRadar could read replies."""
    try:
        return READ in json.loads(TOKEN.read_text(encoding="utf-8"))["login"]["scopes"]
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _access():
    """A fresh access token. Fails before anything is sent."""
    from google.auth.exceptions import GoogleAuthError, RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    try:
        login = Credentials.from_authorized_user_info(json.loads(TOKEN.read_text(encoding="utf-8"))["login"])
        login.refresh(Request())
        return login.token
    except RefreshError as error:
        if error.retryable:
            raise GmailError("Google did not answer. Please try again later.") from error
        TOKEN.unlink(missing_ok=True)
        raise GmailError("The Gmail login has expired. Please connect Gmail again.") from error
    except (OSError, ValueError, KeyError) as error:
        raise GmailError("Gmail is not connected.") from error
    except GoogleAuthError as error:
        raise GmailError("Google cannot be reached. Please check your internet connection.") from error


# ---------------------------------------------------------------- sending

def build(applicant, to, subject, text, files):
    """Build the email. Addresses and titles come from job ads, so they are checked."""
    if not ADDRESS.fullmatch(to or ""):
        raise GmailError("The email address of the company is not valid.")
    if not subject.strip() or not text.strip():
        raise GmailError("The subject or the text is empty.")
    message = EmailMessage()
    message["From"] = formataddr((f"{applicant['first_name']} {applicant['last_name']}", applicant["email"]))
    message["To"] = to
    message["Subject"] = " ".join(subject.split())  # a line break could add hidden recipients
    message.set_content(text)
    for file in map(Path, files):
        try:
            data = file.read_bytes()
        except OSError as error:
            raise GmailError(f"{file.name} is missing. Please create the CV again.") from error
        message.add_attachment(data, maintype="application", subtype="pdf", filename=file.name)
    return message


def deliver(message, access):
    """Hand the email to Gmail exactly once, without automatic retries."""
    try:
        answer = requests.post(SEND_URL, data=message.as_bytes(), timeout=60, allow_redirects=False,
                               headers={"Authorization": f"Bearer {access}", "Content-Type": "message/rfc822"})
    except requests.ConnectTimeout as error:
        raise GmailError("Gmail cannot be reached. Nothing was sent.") from error
    except requests.RequestException as error:
        raise Uncertain from error
    if answer.status_code >= 500:
        raise Uncertain
    if answer.status_code == 403 and "accessNotConfigured" in answer.text:
        raise GmailError("Nothing was sent: the Gmail API is turned off in your Google Cloud project. Turn it on "
                         "(README, \"Connect Gmail\", step 2), wait 5 minutes and try again.")
    if answer.status_code != 200:
        raise GmailError(f"Gmail refused the email (error {answer.status_code}). Nothing was sent.")


def send_test(subject, text, files):
    """Send the same email to the user. It is not an application and not logged."""
    applicant = load_applicant()
    message = build(applicant, applicant["email"], f"[TEST] {subject}", text, files)
    try:
        deliver(message, _access())
    except Uncertain as error:
        raise GmailError("The connection broke. Please check whether the test email arrived.") from error


def send_application(job_id, to, subject, text):
    """Send one application. All safety checks are repeated here with fresh data.

    The log entry is written first: if anything goes wrong in between, the application is
    never sent a second time.
    """
    applicant, limit = load_applicant(), load_profile()["applications"]["daily_limit"]
    with closing(database.connect()) as db:
        row = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        draft, route = store.all_drafts(db).get(job_id), apply_routes.all_routes(db).get(job_id)
        log = applications.all_applications(db)
        if not row or not draft or draft["state"] != "ready":
            raise GmailError("This job has no finished CV.")
        if not route or route["route"] != apply_routes.EMAIL or to != route["email"]:
            raise GmailError("The address has changed. Please open this window again.")
        job = dict(row)
        if job_id in log or applications.earlier_applications(job, log)[0]:
            raise GmailError("You already applied for this role.")
        if applications.sent_today(log) >= limit:
            raise GmailError(f"You have reached your daily limit of {limit} applications.")
        files = [draft["cv_path"], draft["letter_path"]]
        message = build(applicant, to, subject, text, files)
        access = _access()
        if not applications.record(db, job, {**route, "target": to}, files):
            raise GmailError("You already applied for this role.")
        try:
            deliver(message, access)
        except GmailError:  # certainly not sent
            applications.remove(db, job_id)
            database.set_status(db, job_id, job["status"])
            raise


# ---------------------------------------------------------------- reading

class Mailbox:
    """Read-only access for one check."""

    def __init__(self):
        self.headers = {"Authorization": f"Bearer {_access()}"}

    def search(self, query, limit=200):
        """[{"id": ..., "threadId": ...}] of the newest emails that match a Gmail search."""
        found, page = [], None
        while len(found) < limit:
            data = self._get(MESSAGES, {"q": query, "maxResults": 100, **({"pageToken": page} if page else {})})
            found += data.get("messages", [])
            page = data.get("nextPageToken")
            if not page:
                break
        return found[:limit]

    def read(self, message_id):
        return base64.urlsafe_b64decode(self._get(f"{MESSAGES}/{message_id}", {"format": "raw"})["raw"])

    def _get(self, url, parameters):
        try:
            answer = requests.get(url, params=parameters, headers=self.headers, timeout=30)
        except requests.RequestException as error:
            raise GmailError("Gmail cannot be reached. Please check your internet connection.") from error
        if answer.status_code != 200:
            raise GmailError(f"Gmail refused to read the emails (error {answer.status_code}).")
        return answer.json()
