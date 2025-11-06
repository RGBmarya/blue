"""Meeting scheduler bot using the blue SDK.

This module registers a `!schedule` command that accepts a natural language
meeting description, parses it into structured details, and creates a Google
Calendar event. It replies back to the iMessage chat with the outcome.

Environment variables expected:
- BLUEBUBBLES_SERVER_URL
- BLUEBUBBLES_PASSWORD
- OPENAI_API_KEY
- GOOGLE_CREDENTIALS_FILE (path to OAuth client credentials JSON)
- GOOGLE_TOKEN_FILE (path to token.json to cache auth)
- GOOGLE_CALENDAR_ID (default: primary)

Run:
  python -m scheduler
"""

import logging
import os
from datetime import datetime
from typing import Optional, List, Dict, Any
from zoneinfo import ZoneInfo

from blue.core.bot import Bot
from blue.core.message import Message
from blue.decorators.patterns import command


logger = logging.getLogger(__name__)


# ---------------------------
# Configuration
# ---------------------------

# Load environment from project root .env and scheduler/.env if present
try:
    from pathlib import Path
    from dotenv import load_dotenv

    load_dotenv()  # root .env
    load_dotenv(Path(__file__).with_name('.env'))  # scheduler/.env
except Exception:
    # dotenv is optional; env vars can also be exported in the shell
    pass

GOOGLE_CALENDAR_ID = os.getenv("GOOGLE_CALENDAR_ID", "primary")
GOOGLE_CREDENTIALS_FILE = os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json")
GOOGLE_TOKEN_FILE = os.getenv("GOOGLE_TOKEN_FILE", "token.json")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o")
SCHEDULER_EMAIL = os.getenv("SCHEDULER_EMAIL", "").strip()
USER_TIMEZONE_NAME = os.getenv("USER_TIMEZONE", os.getenv("LOCAL_TIMEZONE", "UTC")).strip() or "UTC"


# Common US timezone abbreviations to IANA zone mapping
_ABBREV_TO_TZ: Dict[str, str] = {
    # Pacific
    "PST": "America/Los_Angeles",
    "PDT": "America/Los_Angeles",
    "PT": "America/Los_Angeles",
    # Mountain
    "MST": "America/Denver",
    "MDT": "America/Denver",
    "MT": "America/Denver",
    # Central
    "CST": "America/Chicago",
    "CDT": "America/Chicago",
    "CT": "America/Chicago",
    # Eastern
    "EST": "America/New_York",
    "EDT": "America/New_York",
    "ET": "America/New_York",
    # Others
    "UTC": "UTC",
    "GMT": "Etc/UTC",
}


def _safe_zoneinfo(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:
        # Fallback to UTC on invalid/unknown zone
        return ZoneInfo("UTC")


def _get_user_zone() -> ZoneInfo:
    return _safe_zoneinfo(USER_TIMEZONE_NAME)


def _detect_requested_zone_from_text(text: str) -> Optional[ZoneInfo]:
    import re

    # Look for explicit timezone tokens like "PDT", "EST", "ET", etc.
    tokens = re.findall(r"\b([A-Za-z]{2,4})\b", text.upper())
    for t in tokens:
        if t in _ABBREV_TO_TZ:
            return _safe_zoneinfo(_ABBREV_TO_TZ[t])
    # Also allow full IANA names if user typed them
    m = re.search(r"\b([A-Za-z]+/[A-Za-z_]+)\b", text)
    if m:
        return _safe_zoneinfo(m.group(1))
    return None


# ---------------------------
# Models
# ---------------------------

class MeetingDetails:
    """Lightweight model for meeting details."""

    def __init__(
        self,
        title: str,
        start_datetime: datetime,
        end_datetime: datetime,
        description: Optional[str] = None,
        attendees: Optional[List[str]] = None,
        location: Optional[str] = None,
        timezone_abbreviation: Optional[str] = None,
    ):
        self.title = title
        self.description = description
        self.start_datetime = start_datetime
        self.end_datetime = end_datetime
        self.attendees = attendees or []
        self.location = location
        self.timezone_abbreviation = timezone_abbreviation


# ---------------------------
# Meeting Parser (OpenAI)
# ---------------------------

class MeetingParser:
    """Parses natural language meeting requests using OpenAI."""

    def __init__(self):
        from openai import OpenAI  # lazy import to avoid hard dep if unused

        api_key = os.getenv("OPENAI_API_KEY", "")
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required for meeting parsing")
        self.client = OpenAI(api_key=api_key)
        self.model = OPENAI_MODEL

    def parse_meeting_request(self, text: str) -> Optional[MeetingDetails]:
        import json
        from dateutil import parser as date_parser

        system_prompt = (
            "You are a meeting scheduler assistant. Extract meeting details as JSON.\n\n"
            f"Current date and time: {datetime.now().isoformat()}\n"
            f"User's default timezone: {USER_TIMEZONE_NAME}\n\n"
            "Fields: title, description, start_datetime, end_datetime, attendees[], location.\n"
            "Title should be a short and concise description of the purpose of the meeting. It should not include the names or email addresses of the attendees.\n"
            "Timezone rules: If the user explicitly specifies a timezone (IANA name, common US abbrev like PT/PDT/PST/ET, or numeric offset), interpret the requested wall-clock time in that timezone and output ISO 8601 datetimes with the correct offset. If no timezone is specified, interpret times in the user's default timezone and output ISO 8601 datetimes with that timezone's offset.\n"
            "Other rules: default 1h duration, next business hour if time missing, resolve relative dates, default today/next business day, extract emails.\n"
            "Do not include the email addresses in the title or description.\n"
            "Return ONLY JSON matching: {\n"
            "  \"title\": \"string\",\n"
            "  \"description\": \"string or null\",\n"
            "  \"start_datetime\": \"YYYY-MM-DDTHH:MM:SS[±HH:MM] \" (ISO 8601),\n"
            "  \"end_datetime\": \"YYYY-MM-DDTHH:MM:SS[±HH:MM] \" (ISO 8601),\n"
            "  \"attendees\": [\"email1@example.com\"],\n"
            "  \"location\": \"string or null\",\n"
            "  \"timezone_abbreviation\": \"string or null\"  \n"
            "}"
        )
        user_prompt = f"Parse this meeting request: {text}"

        # Use structured outputs helper with a Pydantic model when available
        try:
            from pydantic import BaseModel

            class MeetingJson(BaseModel):
                title: str
                description: Optional[str] = None
                start_datetime: datetime
                end_datetime: datetime
                attendees: List[str] = []
                location: Optional[str] = None
                timezone_abbreviation: Optional[str] = None

            resp = self.client.responses.parse(
                model=self.model,
                input=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                text_format=MeetingJson
            )


            content_item = resp.output_parsed

            logger.info(f"OpenAI response: {resp.output_parsed}")
            return MeetingDetails(
                title=resp.output_parsed.title or "Meeting",
                description=resp.output_parsed.description,
                start_datetime=resp.output_parsed.start_datetime,
                end_datetime=resp.output_parsed.end_datetime,
                attendees=list(resp.output_parsed.attendees or []),
                location=resp.output_parsed.location,
                timezone_abbreviation=getattr(resp.output_parsed, "timezone_abbreviation", None),
            )
        except Exception as e:
            # # Fallback to manual JSON mode with Responses API
            # resp = self.client.responses.create(
            #     model=self.model,
            #     input=[
            #         {"role": "system", "content": system_prompt},
            #         {"role": "user", "content": user_prompt},
            #     ],
            #     max_output_tokens=300,
            #     text_format={"type": "json_object"},
            # )

            # data = None
            # if hasattr(resp, "output") and resp.output:
            #     first_output = resp.output[0]
            #     if hasattr(first_output, "content") and first_output.content:
            #         first_content_item = first_output.content[0]
            #         if hasattr(first_content_item, "parsed") and first_content_item.parsed:
            #             data = first_content_item.parsed
            #         else:
            #             text_value = None
            #             if hasattr(first_content_item, "text") and hasattr(first_content_item.text, "value"):
            #                 text_value = first_content_item.text.value
            #             if not text_value:
            #                 text_value = getattr(resp, "output_text", None)
            #             if not text_value:
            #                 raise ValueError("Empty content in OpenAI Responses output while expecting JSON")
            #             logger.debug(f"OpenAI raw response text: {str(text_value)[:500]}")
            #             data = json.loads(text_value if isinstance(text_value, str) else str(text_value))
            # if data is None:
            #     output_text = getattr(resp, "output_text", None)
            #     if output_text:
            #         logger.debug(f"OpenAI output_text: {str(output_text)[:500]}")
            #         data = json.loads(output_text if isinstance(output_text, str) else str(output_text))

            # start_dt = date_parser.parse(data["start_datetime"]) if data.get("start_datetime") else None
            # end_dt = date_parser.parse(data["end_datetime"]) if data.get("end_datetime") else None

            # if not start_dt or not end_dt:
            #     return None

            # return MeetingDetails(
            #     title=data.get("title", "Meeting"),
            #     description=data.get("description"),
            #     start_datetime=start_dt,
            #     end_datetime=end_dt,
            #     attendees=data.get("attendees", []) or [],
            #     location=data.get("location"),
            # )
            logger.error(f"Meeting parse failed: {e}")
            return None

    def validate_meeting_details(self, meeting: MeetingDetails) -> tuple[bool, str]:
        from datetime import timedelta, timezone

        # Normalize to aware UTC for safe comparisons
        now = datetime.now(timezone.utc)
        start_dt = meeting.start_datetime
        end_dt = meeting.end_datetime
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=timezone.utc)
        if end_dt.tzinfo is None:
            end_dt = end_dt.replace(tzinfo=timezone.utc)
        if start_dt < now:
            return False, "Meeting start time cannot be in the past"
        if end_dt <= start_dt:
            return False, "Meeting end time must be after start time"
        if end_dt - start_dt > timedelta(hours=8):
            return False, "Meeting duration cannot exceed 8 hours"
        if start_dt > now.replace(year=now.year + 1):
            return False, "Meeting cannot be scheduled more than 1 year in advance"
        return True, ""


# ---------------------------
# Google Calendar Manager
# ---------------------------

class GoogleCalendarManager:
    """Creates events via Google Calendar API."""

    SCOPES = ["https://www.googleapis.com/auth/calendar"]

    def __init__(self):
        self.service = None
        self._authenticate()

    def _authenticate(self) -> None:
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build

            creds = None
            if os.path.exists(GOOGLE_TOKEN_FILE):
                creds = Credentials.from_authorized_user_file(GOOGLE_TOKEN_FILE, self.SCOPES)

            if not creds or not creds.valid:
                if creds and creds.expired and creds.refresh_token:
                    creds.refresh(Request())
                else:
                    if not os.path.exists(GOOGLE_CREDENTIALS_FILE):
                        logger.error(
                            f"Google credentials file not found: {GOOGLE_CREDENTIALS_FILE}"
                        )
                        return
                    flow = InstalledAppFlow.from_client_secrets_file(
                        GOOGLE_CREDENTIALS_FILE, self.SCOPES
                    )
                    creds = flow.run_local_server(port=0)

                with open(GOOGLE_TOKEN_FILE, "w") as token:
                    token.write(creds.to_json())

            self.service = build("calendar", "v3", credentials=creds)
        except Exception as e:
            logger.error(f"Failed to authenticate with Google Calendar: {e}")
            self.service = None

    def create_meeting(self, meeting: MeetingDetails, invitees: Optional[List[str]] = None) -> Optional[str]:
        if not self.service:
            return None

        try:
            attendees: List[Dict[str, Any]] = []
            seen_emails = set()

            def _add_attendee(email: str) -> None:
                e = (email or "").strip()
                if "@" in e:
                    lower = e.lower()
                    if lower not in seen_emails:
                        attendees.append({"email": e})
                        seen_emails.add(lower)

            for a in (meeting.attendees or []) + (invitees or []):
                _add_attendee(a)

            start_block: Dict[str, Any] = {"dateTime": meeting.start_datetime.isoformat()}
            end_block: Dict[str, Any] = {"dateTime": meeting.end_datetime.isoformat()}

            start_tzinfo = getattr(meeting.start_datetime, "tzinfo", None)
            end_tzinfo = getattr(meeting.end_datetime, "tzinfo", None)
            start_tz_key = getattr(start_tzinfo, "key", None)
            end_tz_key = getattr(end_tzinfo, "key", None)

            # Only set timeZone if we have an IANA key or the datetime is naive.
            # If datetime has an explicit offset but no IANA key, omit timeZone so Google uses the offset.
            if start_tz_key:
                start_block["timeZone"] = start_tz_key
            elif start_tzinfo is None:
                start_block["timeZone"] = USER_TIMEZONE_NAME

            if end_tz_key:
                end_block["timeZone"] = end_tz_key
            elif end_tzinfo is None:
                end_block["timeZone"] = USER_TIMEZONE_NAME

            body: Dict[str, Any] = {
                "summary": meeting.title,
                "location": meeting.location,
                "description": meeting.description or "Meeting created via Blue bot",
                "start": start_block,
                "end": end_block,
                "attendees": attendees,
                "reminders": {
                    "useDefault": False,
                    "overrides": [
                        {"method": "email", "minutes": 24 * 60},
                        {"method": "popup", "minutes": 10},
                    ],
                },
            }

            # Add Google Meet if no location specified
            if not meeting.location or "zoom" not in meeting.location.lower():
                body["conferenceData"] = {
                    "createRequest": {
                        "requestId": f"meet-{datetime.now().timestamp()}",
                        "conferenceSolutionKey": {"type": "hangoutsMeet"},
                    }
                }

            created = (
                self.service.events()
                .insert(
                    calendarId=GOOGLE_CALENDAR_ID,
                    body=body,
                    conferenceDataVersion=1 if body.get("conferenceData") else 0,
                )
                .execute()
            )

            return created.get("htmlLink")
        except Exception as e:
            logger.error(f"Failed to create meeting: {e}")
            return None


# Singletons
meeting_parser = MeetingParser()
calendar_manager = GoogleCalendarManager()


# ---------------------------
# Bot setup and handlers
# ---------------------------

bot = Bot(name="Scheduler", port=int(os.getenv("PORT", "8000")), debug=os.getenv("DEBUG", "false").lower() == "true")


def _is_valid_email(email: str) -> bool:
    import re

    return re.match(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$", email) is not None


def _strip_emails_from_text(text: Optional[str]) -> Optional[str]:
    import re

    if text is None:
        return None
    # Remove any email-like substrings and collapse extra whitespace
    without_emails = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "", text)
    return " ".join(without_emails.split()).strip()


@bot.on_message
@command("!schedule")
def schedule_handler(message: Message, args: Optional[str] = None) -> Optional[str]:
    # Immediately acknowledge the scheduling request
    try:
        message.reply("Got it! Give me a sec...")
    except Exception:
        # Non-blocking: if the quick ack fails, continue processing
        pass

    text = (args or "").strip()

    if not text:
        return (
            "📅 Use `!schedule` followed by your request.\n\n"
            "Example: `!schedule Team sync tomorrow at 10am for 30 minutes with john@company.com`\n"
            "You can also add emails explicitly in the text."
        )

    # Parse meeting
    try:
        meeting = meeting_parser.parse_meeting_request(text)
    except Exception as e:
        logger.error(f"Parser error: {e}")
        return "❌ I couldn't parse that request. Please include date/time and attendees."

    if not meeting:
        return "❌ I couldn't understand. Please include date, time, and attendees."

    # Timezone handling simplified: rely on parser outputs.
    # If datetimes are naive, localize to USER_TIMEZONE_NAME. If tz-aware, keep as-is.
    try:
        user_zone = _get_user_zone()
        if meeting.start_datetime.tzinfo is None:
            meeting.start_datetime = meeting.start_datetime.replace(tzinfo=user_zone)
        if meeting.end_datetime.tzinfo is None:
            meeting.end_datetime = meeting.end_datetime.replace(tzinfo=user_zone)
    except Exception as e:
        logger.warning(f"Timezone normalization failed, proceeding with parsed times: {e}")

    # Remove any emails that may have been included in the title text
    meeting.title = _strip_emails_from_text(meeting.title) or meeting.title

    # Validate
    is_valid, err = meeting_parser.validate_meeting_details(meeting)
    if not is_valid:
        return f"❌ {err}"

    # Invite any chat participants whose identifiers look like emails
    try:
        chat_participants = message.chat.get_participants()
    except Exception as e:
        logger.warning(f"Could not fetch chat participants: {e}")
        chat_participants = []

    if SCHEDULER_EMAIL:
        chat_participants.append(SCHEDULER_EMAIL)

    meeting_url = calendar_manager.create_meeting(meeting, invitees=chat_participants)

    if meeting_url:
        start_time = meeting.start_datetime.strftime("%B %d, %Y at %I:%M %p")
        end_time = meeting.end_datetime.strftime("%I:%M %p")
        tz_abbr = None
        try:
            tz_abbr = getattr(meeting, "timezone_abbreviation", None)
            if not tz_abbr:
                name = meeting.start_datetime.tzname()
                if name and not name.startswith(("+", "-")):
                    tz_abbr = name
                else:
                    offset = meeting.start_datetime.utcoffset()
                    if offset is not None:
                        hours = int(offset.total_seconds() // 3600)
                        generic_by_hour = {
                            -8: "PT",
                            -7: "MT",
                            -6: "CT",
                            -5: "ET",
                            0: "UTC",
                        }
                        tz_abbr = generic_by_hour.get(hours, name or "")
        except Exception:
            tz_abbr = None

        tz_text = f" {tz_abbr}" if tz_abbr else ""

        attendees_text = f" with {', '.join(meeting.attendees)}" if meeting.attendees else ""
        location_text = f" at {meeting.location}" if meeting.location else ""

        # Natural, conversational confirmation with link
        return (
            f"Perfect! Just scheduled a {meeting.title}{attendees_text} on {start_time} to {end_time}{tz_text}{location_text}. "
            f"Here’s your calendar link: {meeting_url}"
        )

    return "❌ Failed to create the meeting. Check Google Calendar setup and try again."


if __name__ == "__main__":
    bot.run()


