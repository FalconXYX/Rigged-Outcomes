"""
What a problem in the daily run means, and whose it is to fix:

  config   the setup: a secret or variable missing, the job token or the Gemini key refused, the saved state
           damaged or not this code's format, or lost from a database that was used
  crash    the code: an unexpected exception, or a service saying the code's request is wrong (a model it names
           gone, a request the model, Polymarket or the site's API refuses, an answer in a shape the code does not
           know)
  outside  everything else: a service that still did not answer after its retries (Polymarket, Google News,
           the model, the site's API), a list kept as it was, a step stopped at its time limit

classify() tells them apart from an exception; note() logs one in a line.
"""
from watchlist.common import log

OUTSIDE, CONFIG, CRASH = "outside", "config", "crash"
MESSAGE_CHARS = 240               # one problem, as logged


def _one_line(text, n=MESSAGE_CHARS):
    s = " ".join(str(text).split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def note(message, kind=OUTSIDE):
    """Log one problem in a line; returns the message as logged."""
    msg = _one_line(message)
    log(f"  {'!' if kind == OUTSIDE else 'X'} {msg}")
    return msg


# ── what an exception means ─────────────────────────────────────────────────

# HTTP statuses a service sends when it is busy, down or turning the machine away for now: waiting may help
BUSY_STATUSES = (403, 408, 425, 429)


def busy_status(status):
    return status is None or status in BUSY_STATUSES or status >= 500


def polymarket_kind(e):
    """OUTSIDE for a PolymarketAPIError that waiting may cure: get_json's retries spent (a 429, a 5xx, a network
    error, a page that was not JSON), or a status that says busy or not now (BUSY_STATUSES, 5xx). CRASH for one
    that says the request or the code is wrong: an endpoint retired (410), another 4xx (a request Polymarket
    cannot read), an error payload, or an answer whose shape the code does not know (the v2 move was one)."""
    from pipeline.polymarket_api import RetiredEndpointError
    if isinstance(e, RetiredEndpointError):
        return CRASH
    if str(e).startswith("gave up on "):
        return OUTSIDE
    status = getattr(e, "status", None)
    return OUTSIDE if status is not None and busy_status(status) else CRASH


def _kind(e):
    import requests
    from pipeline.polymarket_api import PolymarketAPIError
    from watchlist import ai, news, sync
    if isinstance(e, PolymarketAPIError):
        return polymarket_kind(e)
    if isinstance(e, news.NewsError):
        return OUTSIDE                                     # Google refusing or not answering: never the code's
    if isinstance(e, ai.GeminiError):
        if e.status in (401, 403) or getattr(e, "config", False):
            return CONFIG
        return CRASH if getattr(e, "refused", False) else OUTSIDE    # refused: a request the API cannot take
    if isinstance(e, sync.ApiError):
        return CONFIG if e.refused else OUTSIDE if e.outage else CRASH
    if isinstance(e, (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError,
                      requests.exceptions.ContentDecodingError)):
        return OUTSIDE
    if isinstance(e, requests.HTTPError):
        return OUTSIDE if busy_status(getattr(e.response, "status_code", None)) else CRASH
    return CRASH                                           # InvalidURL, JSONDecodeError, KeyError, ...: the code


def classify(e):
    """OUTSIDE for what a service raises once its retries are spent, CONFIG for a refused token or key, CRASH
    for anything else, including a request a service says is wrong. An error raised from another (raise ... from
    e: a step that wraps what failed under it) is read as the one it wraps."""
    try:
        for _ in range(5):
            kind = _kind(e)
            if kind != CRASH or e.__cause__ is None:
                return kind
            e = e.__cause__
    except Exception:                                          # the check itself failed: the code is broken
        return CRASH
    return CRASH


def describe(e):
    """Which service did not answer, in a few words, with the error's own words after it."""
    name = type(e).__name__
    try:
        import requests
        from pipeline.polymarket_api import PolymarketAPIError
        from watchlist import ai, news, sync
        site = "Kalshi" if "kalshi.com" in str(getattr(e, "url", None) or "") else "Polymarket"
        who = (f"{site} did not answer" if isinstance(e, PolymarketAPIError) else
               "Google News did not answer" if isinstance(e, news.NewsError) else
               "the model did not answer" if isinstance(e, ai.GeminiError) else
               "the site's API did not answer" if isinstance(e, sync.ApiError) else
               "a network request failed" if isinstance(e, requests.RequestException) else name)
    except Exception:
        who = name
    return f"{who} ({_one_line(e, 120)})"
