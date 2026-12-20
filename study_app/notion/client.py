"""Minimal Notion HTTP client (standard library only). Raises on failure."""
import json
import urllib.error
import urllib.request

from ..settings import TOKEN_FILE

API = "https://api.notion.com/v1"
API_VERSION = "2022-06-28"


def describe_error(e):
    """Readable error text. For HTTP errors it includes the response body, where Notion
    says which property is wrong. The body can be read once: call this once per error."""
    if isinstance(e, urllib.error.HTTPError):
        try:
            body = e.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            body = ""
        return f"HTTP {e.code}: {body}" if body else f"HTTP {e.code}"
    return str(e)


def request(method, path, payload=None, timeout=5):
    token = TOKEN_FILE.read_text().strip()
    req = urllib.request.Request(
        f"{API}/{path}",
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Notion-Version": API_VERSION,
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def create_page(db_id, properties, children=None):
    """Create a page in a database and return its id."""
    payload = {"parent": {"database_id": db_id}, "properties": properties}
    if children:
        payload["children"] = children
    return request("POST", "pages", payload, timeout=15)["id"]


def plain(rich_text):
    """The plain text of a Notion rich_text array."""
    return "".join(x.get("plain_text", "") for x in rich_text)
