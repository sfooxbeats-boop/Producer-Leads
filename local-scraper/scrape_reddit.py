"""
Local Reddit lead source, alongside Apify (Threads) and scrape_threads.py.
Runs on this PC via Windows Task Scheduler.

REWRITTEN 2026-12-04 -- the HTML-scraping version was dead
====================================================================
Every https://www.reddit.com/r/<sub>/search/ request returned 403 from about
2026-11-14 onward, including through the real-Chrome Scrapling path that used
to work. scraper.log has 576 of them and Reddit contributed zero leads for
three weeks.

old.reddit.com is not a way around it. It answers 200, which looks like
success, but the body is a "Welcome to Reddit / Log in or sign up" wall with
no results in it at all -- verified 2026-12-04. Reddit has closed anonymous
search on both hosts, the same way it closed the .json shortcut after the 2023
API pricing change.

So this version talks to Reddit's OFFICIAL Data API, which is the one route
Reddit actually sanctions. That turned out to be better than what it replaced:

  * ONE request per subreddit/keyword pair instead of 1 + N. The old scraper
    needed a second page fetch per post purely to discover the author, because
    the HTML search page omitted it. The API returns `author` in the listing,
    so MAX_DETAIL_FETCHES and its 25-post-per-run ceiling are both gone.
  * The post BODY arrives too (`selftext`). The old scraper only ever had the
    title, so Gemini was judging "Need beats" with no context. ingest-leads
    already joins title + selftext -- it was built for this and never fed it.
  * No Chrome, no Scrapling, no browser launch. Runs in about a second and
    stops competing with the Threads scraper for Chrome.

WHAT IT DOES NOT DO: send anything
====================================================================
Reddit's own Spam policy lists "sending large amounts of unsolicited chat or
private messages" as a likely violation, and treats automated tools used that
way as spam regardless of whether the messages are hand-written. Individual
subreddits are stricter still; most of the ones below restrict PMs outright.
Automating the outreach would risk the account the DMs have to be sent from,
for exactly the reason the no-login design of this whole folder exists.

So this script discovers leads and nothing else. ingest-leads puts a
PRE-FILLED Reddit compose link on each Telegram message -- Gemini's DM is
already in the box, so sending is one tap and a human decision.

CREDENTIALS (one-time setup, free, no card)
====================================================================
  1. Sign in to Reddit, go to https://www.reddit.com/prefs/apps
  2. "create another app..." at the bottom
  3. name: producer-leads   type: SCRIPT
     redirect uri: http://localhost:8080   (unused, but required)
  4. "create app". The ID is the string under the app name; the secret is
     labelled "secret".
  5. Put both in the project .env (already gitignored):
         REDDIT_CLIENT_ID=...
         REDDIT_CLIENT_SECRET=...
  6. Verify with:  venv\\Scripts\\python.exe scrape_reddit.py --check

This uses app-only OAuth (`grant_type=client_credentials`), so it needs the
app's id and secret and NEVER the Reddit account password. The other documented
flow (`grant_type=password`) does want the password; it is deliberately not
used here.

USAGE
  python scrape_reddit.py                            # all pairs, sends leads
  python scrape_reddit.py --check                    # verify setup, send nothing
  python scrape_reddit.py --dry-run                  # full run, print only
  python scrape_reddit.py makinghiphop "need beats"  # one pair, for testing
"""

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

INGEST_URL = "https://hylrkrfmxsnocauibqnt.supabase.co/functions/v1/ingest-leads?platform=reddit"
TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API_HOST = "https://oauth.reddit.com"

# Reddit asks for a descriptive User-Agent that identifies the app.
UA = "windows:producer-leads:v2.0 (local lead finder)"

FRESHNESS_DAYS = 7
MAX_PER_QUERY = 50       # API allows up to 100; 50 is plenty per keyword
SELFTEXT_CHARS = 1200    # cap the body so one essay can't bloat a Gemini batch
PAUSE_BETWEEN_CALLS = 1.0

# (subreddit, search phrase).
#
# BEATS ONLY as of 2026-12-04. The four mixing/mastering/podcast-editing pairs
# that used to be here were removed: the Gemini filter was narrowed to beats on
# 2026-11-14, so every lead they produced was classified IRRELEVANT by design.
# They were spending requests and Gemini calls to manufacture rejects.
#
# All four subreddits below are ones the old scraper returned real results from
# before the 403s, so they are known to exist and to carry this kind of post.
SUBREDDIT_KEYWORDS = [
    ("makinghiphop", "looking for producer"),
    ("makinghiphop", "need beats"),
    ("makinghiphop", "looking for beats"),
    ("makinghiphop", "buy beats"),
    ("trapproduction", "need beats"),
    ("Beatmakers", "need beats"),
    ("Beatmakers", "selling beats"),       # finds PRODUCERs -- the loopgem audience
    ("WeAreTheMusicMakers", "looking for beats"),
]

# Accounts that are never a lead.
SKIP_AUTHORS = {"[deleted]", "AutoModerator", "automoderator", ""}


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def load_credentials() -> tuple[str, str]:
    """Read the app id/secret from the environment, falling back to project .env."""
    cid = os.environ.get("REDDIT_CLIENT_ID", "").strip()
    secret = os.environ.get("REDDIT_CLIENT_SECRET", "").strip()

    if not (cid and secret):
        env_path = Path(__file__).resolve().parent.parent / ".env"
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                val = val.strip().strip('"').strip("'")
                if key.strip() == "REDDIT_CLIENT_ID" and not cid:
                    cid = val
                elif key.strip() == "REDDIT_CLIENT_SECRET" and not secret:
                    secret = val

    if not (cid and secret):
        log("No Reddit API credentials found.")
        log("Add these two lines to the project .env, then re-run:")
        log("    REDDIT_CLIENT_ID=...")
        log("    REDDIT_CLIENT_SECRET=...")
        log("Get them free at https://www.reddit.com/prefs/apps (app type: script).")
        log("See the setup steps in this file's docstring.")
        sys.exit(1)

    return cid, secret


_token_cache: dict = {"token": None, "expires_at": 0.0}


def get_token() -> str:
    """App-only bearer token. Cached; Reddit's tokens last an hour."""
    if _token_cache["token"] and time.time() < _token_cache["expires_at"]:
        return _token_cache["token"]

    cid, secret = load_credentials()
    basic = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    body = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode()

    req = urllib.request.Request(TOKEN_URL, data=body, method="POST", headers={
        "Authorization": f"Basic {basic}",
        "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            data = json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")[:300]
        if e.code == 401:
            log("Reddit rejected the credentials (401). The id or secret is wrong,")
            log("or the app was registered as something other than 'script'.")
        else:
            log(f"Token request failed: HTTP {e.code} {e.reason} -- {detail}")
        sys.exit(1)

    token = data.get("access_token")
    if not token:
        log(f"Token response had no access_token: {data}")
        sys.exit(1)

    # Refresh a little early rather than racing the expiry mid-run.
    _token_cache["token"] = token
    _token_cache["expires_at"] = time.time() + float(data.get("expires_in", 3600)) - 300
    return token


def api_get(path: str, params: dict) -> dict | None:
    """GET one API endpoint. Returns parsed JSON, or None on a handled failure."""
    url = f"{API_HOST}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={
        "Authorization": f"bearer {get_token()}",
        "User-Agent": UA,
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            payload = json.loads(res.read().decode("utf-8"))
            # Reddit reports the live quota on every response. We use ~8 calls a
            # run against 100/min, so this should never bite -- log it if it does.
            remaining = res.headers.get("x-ratelimit-remaining")
            if remaining is not None:
                try:
                    if float(remaining) < 10:
                        reset = res.headers.get("x-ratelimit-reset", "?")
                        log(f"  rate limit nearly spent ({remaining} left, resets in {reset}s)")
                        time.sleep(10)
                except ValueError:
                    pass
            return payload
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")[:200]
        log(f"  API {path} -> HTTP {e.code} {e.reason} {detail}")
        return None
    except Exception as e:
        log(f"  API {path} -> {type(e).__name__}: {e}")
        return None


def search(subreddit: str, query: str) -> list[dict]:
    """Search one subreddit for one phrase. One request, authors included."""
    data = api_get(f"/r/{subreddit}/search", {
        "q": query,
        "restrict_sr": 1,       # this subreddit only
        "sort": "new",          # newest first, same reasoning as Threads' searchSort
        "t": "month",           # no point pulling years of history
        "limit": MAX_PER_QUERY,
        "type": "link",         # posts, not comments or users
        "raw_json": 1,          # &amp; stays &
    })
    if not data:
        return []

    out = []
    for child in data.get("data", {}).get("children", []):
        d = child.get("data") or {}
        author = (d.get("author") or "").strip()
        if author in SKIP_AUTHORS:
            continue
        if d.get("stickied"):
            continue            # pinned mod/announcement post, never a lead
        post_id = d.get("id")
        title = (d.get("title") or "").strip()
        if not (post_id and title):
            continue
        out.append({
            "id": post_id,
            "username": author,
            "title": title,
            "selftext": (d.get("selftext") or "").strip()[:SELFTEXT_CHARS],
            "url": "https://www.reddit.com" + (d.get("permalink") or ""),
            "created_utc": d.get("created_utc") or 0,
            "subreddit": d.get("subreddit") or subreddit,
        })
    return out


def is_fresh(created_utc: float) -> bool:
    if not created_utc:
        return True             # unknown age -- let the server-side check decide
    age_days = (time.time() - float(created_utc)) / 86400
    return age_days <= FRESHNESS_DAYS


def send_batch(posts: list[dict]) -> dict:
    body = json.dumps(posts).encode("utf-8")
    req = urllib.request.Request(
        INGEST_URL, data=body, method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=280) as res:
        return json.loads(res.read().decode("utf-8"))


def run_check() -> None:
    """Validate the setup end to end without sending anything anywhere."""
    log("Checking Reddit API setup...")
    cid, _ = load_credentials()
    log(f"  credentials found (client_id ends ...{cid[-4:]})")

    get_token()
    log("  app-only token obtained OK")

    sub, kw = SUBREDDIT_KEYWORDS[0]
    log(f"  test search: r/{sub} \"{kw}\"")
    results = search(sub, kw)
    log(f"  returned {len(results)} posts")
    for p in results[:3]:
        age = (time.time() - float(p["created_utc"])) / 86400
        log(f"    u/{p['username']:<20} {age:4.1f}d  {p['title'][:60]}")

    if results:
        log("Setup works. Nothing was sent. Run without --check to go live.")
    else:
        log("Token works but the search returned nothing. Either the phrase has")
        log("no recent matches, or app-only tokens cannot reach search -- the")
        log("HTTP line above would say so if it was refused.")


def main() -> None:
    args = [a for a in sys.argv[1:]]
    if "--check" in args:
        run_check()
        return
    dry_run = "--dry-run" in args
    positional = [a for a in args if not a.startswith("--")]

    pairs = [(positional[0], positional[1])] if len(positional) >= 2 else SUBREDDIT_KEYWORDS

    log(f"Starting Reddit scrape via official API -- {len(pairs)} pair(s)")
    get_token()

    found: dict[str, dict] = {}
    for sub, kw in pairs:
        log(f"Searching r/{sub}: \"{kw}\"")
        results = search(sub, kw)
        log(f"  found {len(results)} posts")
        for p in results:
            found[p["id"]] = p      # dedupe across overlapping pairs
        time.sleep(PAUSE_BETWEEN_CALLS)

    fresh = [p for p in found.values() if is_fresh(p["created_utc"])]
    log(f"Unique posts: {len(found)}, inside {FRESHNESS_DAYS} days: {len(fresh)}")

    if not fresh:
        log("Nothing to send.")
        return

    payload = [{
        "id": p["id"],
        "username": p["username"],
        "title": p["title"],
        "selftext": p["selftext"],
        "url": p["url"],
        "date": datetime.fromtimestamp(
            float(p["created_utc"]), tz=timezone.utc).isoformat(),
    } for p in fresh]

    if dry_run:
        log("--dry-run: not sending. Posts that would go to ingest-leads:")
        for p in payload:
            log(f"  u/{p['username']:<20} {p['title'][:70]}")
        return

    try:
        result = send_batch(payload)
        log(f"Sent to ingest-leads: {result}")
    except Exception as e:
        log(f"Failed to send batch: {e}")


if __name__ == "__main__":
    main()
