"""The paper fund in the cloud (optional): a Cloudflare Worker trades it around the clock, so the Mac only has to send up
each scan's Picks. Set MARKET_SKEW_CLOUD_URL and MARKET_SKEW_CLOUD_TOKEN in config/local.env (gitignored) to use it;
without them the Mac trades the fund itself, as before. The Worker's code is in cloud/."""
import json
import os
import urllib.error
import urllib.request

URL_ENV, TOKEN_ENV = "MARKET_SKEW_CLOUD_URL", "MARKET_SKEW_CLOUD_TOKEN"
TIMEOUT = 60  # a push trades straight away, which takes a few seconds of Alpaca calls
PICK_FIELDS = ("symbol", "entry", "stop", "target", "until")


class CloudError(RuntimeError):
    pass


def _base() -> str:
    return os.environ.get(URL_ENV, "").strip().rstrip("/")


def enabled() -> bool:
    return _base().startswith("https://") and bool(os.environ.get(TOKEN_ENV))


def _send(method: str, path: str, body: dict | None = None, opener=urllib.request.urlopen) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(_base() + path, data=data, method=method, headers={
        "Authorization": f"Bearer {os.environ.get(TOKEN_ENV, '')}", "Content-Type": "application/json",
        "Accept": "application/json", "User-Agent": "market-skew"})
    try:
        with opener(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        raise CloudError(f"The cloud fund said {error.code} to {method} {path}: {detail}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise CloudError(f"Could not reach the cloud fund: {error}") from None


def push(picks: list[dict], date: str, rate: float | None, opener=urllib.request.urlopen) -> dict:
    """Sends a scan's Picks; the Worker saves them and trades at once (or at its next run if busy)."""
    try:
        body = {"date": date, "rate": rate, "picks": [{k: p[k] for k in PICK_FIELDS} for p in picks]}
    except (KeyError, TypeError) as error:
        raise CloudError(f"A pick is missing {error}; nothing was sent") from None
    return _send("POST", "/picks", body, opener)


def state(opener=urllib.request.urlopen) -> dict:
    """The fund's record: trades, log, start, last run and last error."""
    return _send("GET", "/state", opener=opener)
