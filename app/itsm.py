import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

INCIDENT_PATH = "/api/now/table/incident"
REQUEST_PATH = "/api/now/table/sc_req_item"
FIELDS = "number,short_description,state,priority,sys_updated_on"
QUERY = "active=true^ORDERBYDESCsys_updated_on"


class ItsmError(Exception):
    pass


def clean_base_url(value: str) -> str:
    text = " ".join(value.split())
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ItsmError("Use an http or https address for the ITSM tool, without a username in the address.")
    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "metadata.google.internal"} or host.startswith("169.254."):
        raise ItsmError("That address cannot be used for the ITSM tool.")
    return text.rstrip("/")


def fetch_json(url: str, headers: dict, timeout: int = 12) -> dict:
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(1_000_001)
    except HTTPError as exc:
        raise ItsmError(f"The ITSM tool returned {exc.code}.") from exc
    except URLError as exc:
        raise ItsmError("The ITSM tool could not be reached.") from exc
    if len(raw) > 1_000_000:
        raise ItsmError("The ITSM response was too large.")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ItsmError("The ITSM tool did not return JSON.") from exc
    if not isinstance(payload, (dict, list)):
        raise ItsmError("The ITSM tool did not return a list of records.")
    return payload


def _records(payload) -> list[dict]:
    rows = payload.get("result") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ItsmError("The ITSM tool did not return a list of records.")
    cleaned = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        cleaned.append(
            {
                "number": str(row.get("number") or ""),
                "title": str(row.get("short_description") or row.get("description") or ""),
                "state": str(row.get("state") or ""),
                "priority": str(row.get("priority") or ""),
                "updated": str(row.get("sys_updated_on") or row.get("updated") or ""),
            }
        )
    return cleaned


def _table_url(base: str, path: str) -> str:
    query = urlencode(
        {
            "sysparm_query": QUERY,
            "sysparm_limit": "40",
            "sysparm_display_value": "true",
            "sysparm_fields": FIELDS,
        }
    )
    return f"{base}{path}?{query}"


def dashboard(base_url: str, token: str, username: str, password: str) -> dict:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    elif username and password:
        import base64

        basic = base64.b64encode(f"{username}:{password}".encode()).decode()
        headers["Authorization"] = f"Basic {basic}"
    incidents = _records(fetch_json(_table_url(base_url, INCIDENT_PATH), headers))
    requests = _records(fetch_json(_table_url(base_url, REQUEST_PATH), headers))
    return {
        "configured": True,
        "base_url": base_url,
        "summary": {
            "incidents": len(incidents),
            "requests": len(requests),
            "priority_one": sum(1 for row in incidents + requests if row["priority"] in {"1", "1 - Critical"}),
        },
        "incidents": incidents,
        "requests": requests,
    }
