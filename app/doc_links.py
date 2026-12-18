"""Validation shared by named SharePoint/documentation links."""
from urllib.parse import urlsplit

LINK_LABEL_MAX_LEN = 200
LINK_URL_MAX_LEN = 8192


def validate_link(label: str, url: str, url_error: str) -> str:
    """Return an error message, or an empty string when the link is acceptable."""
    if not label or len(label) > LINK_LABEL_MAX_LEN:
        return f"Enter a link name of 1 to {LINK_LABEL_MAX_LEN} characters."
    try:
        parsed = urlsplit(url)
        valid = (
            parsed.scheme == "https" and bool(parsed.hostname)
            and parsed.username is None and parsed.password is None
            and parsed.port in (None, 443)
            and not any(char.isspace() or ord(char) < 32 for char in url)
            and "\\" not in url and len(url) <= LINK_URL_MAX_LEN
        )
    except ValueError:
        valid = False
    return "" if valid else url_error
