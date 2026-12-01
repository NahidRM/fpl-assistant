"""HTTP access to the FPL API. The only module in the pipeline that touches the network."""
import json
import time
import urllib.error
import urllib.request

BASE = "https://fantasy.premierleague.com/api"
USER_AGENT = "Mozilla/5.0 (compatible; fpl-assistant/1.0; +https://github.com/NahidRM/fpl-assistant)"
TRANSIENT_STATUS = {403, 429, 500, 502, 503, 504}


class FetchError(RuntimeError):
    """Raised when a URL cannot be fetched. Callers must not commit partial data."""


def fetch_json(url, *, retries=4, backoff=2.0, opener=urllib.request.urlopen):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with opener(req, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code not in TRANSIENT_STATUS:
                raise FetchError("%s returned %s" % (url, exc.code)) from exc
            last = exc
        except Exception as exc:  # network errors, malformed JSON
            last = exc
        if attempt < retries - 1 and backoff:
            time.sleep(backoff * (2 ** attempt))
    raise FetchError("%s failed after %d attempts: %r" % (url, retries, last))


def fetch_bootstrap(**kwargs):
    return fetch_json(BASE + "/bootstrap-static/", **kwargs)


def fetch_fixtures(**kwargs):
    return fetch_json(BASE + "/fixtures/", **kwargs)


def fetch_event_live(gameweek, **kwargs):
    return fetch_json("%s/event/%s/live/" % (BASE, int(gameweek)), **kwargs)


def fetch_entry(team_id, **kwargs):
    return fetch_json("%s/entry/%s/" % (BASE, int(team_id)), **kwargs)


def fetch_entry_history(team_id, **kwargs):
    return fetch_json("%s/entry/%s/history/" % (BASE, int(team_id)), **kwargs)


def fetch_entry_transfers(team_id, **kwargs):
    return fetch_json("%s/entry/%s/transfers/" % (BASE, int(team_id)), **kwargs)


def fetch_entry_picks(team_id, gameweek, **kwargs):
    return fetch_json("%s/entry/%s/event/%s/picks/" % (BASE, int(team_id), int(gameweek)), **kwargs)


def fetch_entry_bundle(team_id, **kwargs):
    """Entry, history, transfers, and the latest gameweek of picks that exists."""
    entry = fetch_entry(team_id, **kwargs)
    history = fetch_entry_history(team_id, **kwargs)
    transfers = fetch_entry_transfers(team_id, **kwargs)
    current = int(entry.get("current_event") or 1)
    picks = None
    gameweek = None
    last_error = None
    for candidate in (current + 1, current, max(current - 1, 1)):
        try:
            picks = fetch_entry_picks(team_id, candidate, **kwargs)
            gameweek = candidate
            break
        except FetchError as exc:
            last_error = exc
            if "returned 404" not in str(exc):
                raise
    if picks is None:
        raise FetchError("entry %s picks were not available: %s" % (team_id, last_error))
    return {
        "entry": entry,
        "history": history,
        "transfers": transfers,
        "picks": picks,
        "gameweek": gameweek,
    }
