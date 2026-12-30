"""Field rules for patient data.

This is the single source of truth: the REST API and the voice agent both call these
functions. Each one returns a normalised value or raises ValueError with a message that is
clear enough for an API client to read and for the agent to say to a caller.
"""

import re
from datetime import UTC, date, datetime

from email_validator import EmailNotValidError, validate_email

SEX_VALUES = ("Male", "Female", "Other", "Decline to Answer")

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "AS": "American Samoa", "GU": "Guam", "MP": "Northern Mariana Islands",
    "PR": "Puerto Rico", "VI": "U.S. Virgin Islands",
}  # fmt: skip
_STATE_BY_NAME = {name.lower(): code for code, name in STATES.items()}

_NAME = re.compile(r"[^\W\d_]+(?:[-' ][^\W\d_]+)*")
_ZIP = re.compile(r"(\d{5})(?:-?(\d{4}))?")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_OLDEST_BIRTH_YEAR = 1900


def clean_text(value: str, label: str, max_length: int) -> str:
    """Strip control characters, collapse whitespace and enforce length."""
    text = " ".join(_CONTROL_CHARS.sub(" ", value).split())
    if not text:
        raise ValueError(f"{label} cannot be blank")
    if len(text) > max_length:
        raise ValueError(f"{label} must be {max_length} characters or fewer")
    return text


def clean_name(value: str, label: str) -> str:
    text = clean_text(value.replace("\u2019", "'"), label, 50)
    if not _NAME.fullmatch(text):
        raise ValueError(f"{label} can only contain letters, hyphens and apostrophes")
    return text


def parse_birth_date(value: str | date) -> date:
    """Accept MM/DD/YYYY (the documented format) or ISO YYYY-MM-DD."""
    parsed = value if isinstance(value, date) else None
    if parsed is None:
        for pattern in ("%m/%d/%Y", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(value.strip(), pattern).date()
                break
            except ValueError:
                continue
    if parsed is None:
        raise ValueError("Date of birth must be a real calendar date in MM/DD/YYYY format")
    if parsed > datetime.now(UTC).date():
        raise ValueError("Date of birth cannot be in the future")
    if parsed.year < _OLDEST_BIRTH_YEAR:
        raise ValueError(f"Date of birth must be in {_OLDEST_BIRTH_YEAR} or later")
    return parsed


def clean_sex(value: str) -> str:
    for option in SEX_VALUES:
        if value.strip().lower() == option.lower():
            return option
    raise ValueError(f"Sex must be one of: {', '.join(SEX_VALUES)}")


def clean_phone(value: str, label: str) -> str:
    """Return ten bare digits.

    Only the area code is checked against the numbering plan. The exchange is not, so that
    familiar fictional numbers such as 555-123-4567 work in demos.
    """
    if re.search(r"[^\d\s().+\-]", value):
        raise ValueError(f"{label} can only contain digits and phone punctuation")
    digits = re.sub(r"\D", "", value)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        raise ValueError(f"{label} must have 10 digits, but {len(digits)} were given")
    if digits[0] in "01":
        raise ValueError(f"{label} must start with a valid U.S. area code")
    return digits


def clean_email(value: str) -> str:
    try:
        return validate_email(value.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise ValueError("Email must be a valid address such as name@example.com") from exc


def clean_state(value: str) -> str:
    """Accept a two-letter code or a full state name; return the code."""
    text = " ".join(value.split())
    code = _STATE_BY_NAME.get(text.lower(), text.upper())
    if code not in STATES:
        raise ValueError("State must be a valid U.S. state")
    return code


def clean_zip(value: str) -> str:
    match = _ZIP.fullmatch(value.strip())
    if not match:
        raise ValueError("ZIP code must be 5 digits, or 9 digits for ZIP+4")
    return "-".join(part for part in match.groups() if part)


def clean_member_id(value: str) -> str:
    text = re.sub(r"[\s-]", "", value).upper()
    if not re.fullmatch(r"[A-Z0-9]{1,50}", text):
        raise ValueError("Insurance member ID can only contain letters and numbers")
    return text
