"""
Find music businesses (studios, labels, production companies) that publish a
contact email, and build a prospect list for custom beat work.

This is deliberately SEPARATE from the Threads/Reddit lead pipeline and from
the loopgem.com store funnel. Different audience (businesses, not artists),
different offer (custom beat production), different channel (email, not DM),
so it gets its own storage and its own script.

WHY GOOGLE MAPS AND NOT A SCRAPER
---------------------------------
Google's Places API is the official, paid-but-free-at-our-volume route, and it
is allowed. The important finding (verified 2026-11-14 against the Place
Details field list): **the Places API has no email field at all.** What it does
give is `websiteUri`, and businesses publish a contact address on their own
site on purpose. So the pipeline is:

    Places text search  ->  business + website     (this file)
    business website    ->  public contact email   (enrich.py)

COST
----
Google retired the old $200 monthly credit in March 2025; free usage is now
per-SKU. `websiteUri` is an Enterprise-tier field, and asking for ANY
Enterprise field prices the whole call at Enterprise — 1,000 free calls/month.
The trick that makes that plenty: one text search returns up to 60 businesses
across 3 pages. So the budget is roughly:

    1,000 searches/month  x  up to 60 businesses  =  far more than we need

MAX_SEARCHES below is a hard stop well inside that, so a runaway loop cannot
produce a bill.

USAGE
-----
    python discover.py --osm                 # free, no key, works right now
    python discover.py --country GB US       # Google Places (needs a key)
    python discover.py --country GB --dry-run # show the queries, call nothing
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
DB_PATH = HERE / "prospects.db"

PLACES_URL = "https://places.googleapis.com/v1/places:searchText"

# Only the fields we actually use. websiteUri is the expensive one and the
# whole point; adding more Enterprise fields costs nothing extra once the call
# is already Enterprise-priced, but keep the mask tight anyway.
FIELD_MASK = ",".join([
    "places.id",
    "places.displayName",
    "places.formattedAddress",
    "places.websiteUri",
    "places.primaryTypeDisplayName",
    "nextPageToken",
])

# Hard ceiling on API calls per run. Cannot be raised by a config typo.
MAX_SEARCHES = 120

# The kinds of business that commission custom beats or pass the work on.
QUERIES = [
    "recording studio",
    "record label",
    "music production company",
    "music studio",
    "independent record label",
]

# English-speaking markets the owner asked for, plus France.
#
# NOTE ON CANADA: Canada is in the list but DISABLED by default. Its anti-spam
# law (CASL) is the strictest of the five — penalties reach $10m, and the
# "conspicuous publication" route we would be relying on requires that the
# address was published BY that person. The Federal Court of Appeal's
# CompuFinder decision found this may not hold when the address came from a
# third-party directory, which is exactly our case. Enable it only
# deliberately, with --country CA.
CITIES = {
    "GB": ["London", "Manchester", "Birmingham", "Leeds", "Glasgow",
           "Bristol", "Liverpool", "Nottingham", "Sheffield", "Cardiff"],
    "US": ["Los Angeles", "New York", "Atlanta", "Chicago", "Houston",
           "Miami", "Nashville", "Detroit", "Philadelphia", "Dallas",
           "Phoenix", "Seattle", "Las Vegas", "Memphis"],
    "AU": ["Sydney", "Melbourne", "Brisbane", "Perth", "Adelaide"],
    "FR": ["Paris", "Lyon", "Marseille", "Lille", "Toulouse", "Bordeaux"],
    "CA": ["Toronto", "Montreal", "Vancouver", "Calgary", "Ottawa"],
}

DEFAULT_COUNTRIES = ["GB", "US", "AU"]   # CA and FR are opt-in


# ── storage ──────────────────────────────────────────────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS prospects (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  source        TEXT NOT NULL,          -- 'google_places' | 'osm'
  source_id     TEXT UNIQUE NOT NULL,   -- place id / osm id: kills duplicates
  name          TEXT NOT NULL,
  category      TEXT,                   -- what we searched for
  biz_type      TEXT,                   -- what Google calls it
  country       TEXT,
  city          TEXT,
  address       TEXT,
  website       TEXT,
  email         TEXT,
  email_source  TEXT,                   -- which page it came from
  email_checked INTEGER DEFAULT 0,      -- 1 = we already looked, even if none
  status        TEXT DEFAULT 'new',     -- new|queued|sent|replied|won|lost|do_not_contact
  found_at      TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_email_checked ON prospects(email_checked);
CREATE INDEX IF NOT EXISTS idx_status ON prospects(status);

-- Addresses we must never contact again. Checked BEFORE any draft is written,
-- not just before sending.
CREATE TABLE IF NOT EXISTS suppressions (
  match    TEXT PRIMARY KEY,            -- email or bare domain
  reason   TEXT,
  added_at TEXT DEFAULT (datetime('now'))
);
"""


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    return conn


def save(conn: sqlite3.Connection, row: dict) -> bool:
    """Insert one prospect. Returns True if it was new."""
    try:
        conn.execute(
            """INSERT INTO prospects
               (source, source_id, name, category, biz_type, country, city,
                address, website)
               VALUES (:source, :source_id, :name, :category, :biz_type,
                       :country, :city, :address, :website)""", row)
        return True
    except sqlite3.IntegrityError:
        return False      # already have it


# ── Google Places ────────────────────────────────────────────────────────────

def api_key() -> str | None:
    k = os.environ.get("GOOGLE_MAPS_API_KEY")
    if k:
        return k.strip()
    # Fall back to the project .env so the key lives in one place.
    env = HERE.parent / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith("GOOGLE_MAPS_API_KEY"):
                return line.split("=", 1)[1].strip().strip('"\'')
    return None


def places_search(key: str, query: str, region: str,
                  page_token: str | None = None) -> dict:
    body = {"textQuery": query, "pageSize": 20,
            "regionCode": region, "languageCode": "en"}
    if page_token:
        body["pageToken"] = page_token
    req = urllib.request.Request(
        PLACES_URL,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "X-Goog-Api-Key": key,
                 "X-Goog-FieldMask": FIELD_MASK},
        method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def run_places(countries: list[str], dry_run: bool) -> None:
    key = api_key()
    if not key and not dry_run:
        sys.exit(
            "No GOOGLE_MAPS_API_KEY found.\n"
            "Add it to the project .env as:  GOOGLE_MAPS_API_KEY=AIza...\n"
            "Get one free at https://console.cloud.google.com/google/maps-apis\n"
            "(enable 'Places API (New)'). Or run with --osm to use the free\n"
            "OpenStreetMap source instead, which needs no key.")

    jobs = [(c, city, q) for c in countries for city in CITIES[c] for q in QUERIES]
    if len(jobs) > MAX_SEARCHES:
        print(f"! {len(jobs)} searches planned, capping at {MAX_SEARCHES} "
              f"to stay inside the free tier. Re-run to continue "
              f"(duplicates are skipped automatically).")
        jobs = jobs[:MAX_SEARCHES]

    if dry_run:
        print(f"Would run {len(jobs)} searches, up to 60 businesses each:")
        for c, city, q in jobs[:15]:
            print(f"  [{c}] {q} in {city}")
        if len(jobs) > 15:
            print(f"  ... and {len(jobs) - 15} more")
        return

    conn = db()
    calls = new_total = seen_total = 0

    for country, city, query in jobs:
        text = f"{query} in {city}"
        token, page = None, 0
        while page < 3:                      # 3 pages x 20 = the 60-result cap
            try:
                data = places_search(key, text, country, token)
                calls += 1
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="ignore")[:300]
                print(f"  ! HTTP {e.code} on '{text}': {detail}")
                if e.code in (403, 429):     # key or quota problem: stop now
                    print("  ! stopping so we don't hammer a failing key")
                    conn.commit()
                    return
                break
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                print(f"  ! network error on '{text}': {e}")
                break

            places = data.get("places", [])
            seen_total += len(places)
            new_here = 0
            for p in places:
                if not p.get("websiteUri"):
                    continue                 # no website means no email to find
                if save(conn, {
                    "source": "google_places",
                    "source_id": p["id"],
                    "name": (p.get("displayName") or {}).get("text") or "?",
                    "category": query,
                    "biz_type": (p.get("primaryTypeDisplayName") or {}).get("text"),
                    "country": country,
                    "city": city,
                    "address": p.get("formattedAddress"),
                    "website": p["websiteUri"],
                }):
                    new_here += 1
            new_total += new_here
            conn.commit()

            token = data.get("nextPageToken")
            page += 1
            if not token:
                break
            time.sleep(1.2)                  # next-page tokens need a moment

        print(f"  [{country}] {text:<48} +{new_here} new")

    conn.close()
    print(f"\n{calls} API calls | {seen_total} businesses seen | "
          f"{new_total} new prospects stored")


# ── OpenStreetMap (free, no key) ─────────────────────────────────────────────

OVERPASS_MIRRORS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)


def run_osm(countries: list[str]) -> None:
    """
    Free fallback so the pipeline can be tested with zero signup.

    Coverage is genuinely poor for this purpose — measured 2026-11-14, OSM holds
    only ~2,270 audio/music studios WORLDWIDE and most are European radio
    stations, not music studios. Use it to prove the pipeline works, then
    switch to Places for real volume.
    """
    q = """
    [out:json][timeout:180];
    (
      nwr["studio"~"audio|recording|music"]["website"];
      nwr["studio"~"audio|recording|music"]["contact:website"];
      nwr["office"="record_company"];
      // Deliberately NOT shop=music. That tag is RETAIL - record shops and
      // instrument stores (tested 2026-11-14: Fopp, Goldmine Records, Hobgoblin
      // Music). They don't commission beats, and they dragged the email hit
      // rate down from 50% to 30% by filling the queue with noise.
    );
    out tags center;
    """
    # The public Overpass instances throw 502/504 when busy — it is not a bad
    # query, it is a shared free service. Try the mirrors before giving up.
    els = None
    for host in OVERPASS_MIRRORS:
        print(f"Querying OpenStreetMap via {host.split('/')[2]} (free, no key)...")
        try:
            req = urllib.request.Request(
                host, data=urllib.parse.urlencode({"data": q}).encode(),
                headers={"User-Agent": "producer-leads-b2b/1.0"})
            with urllib.request.urlopen(req, timeout=240) as r:
                els = json.loads(r.read().decode())["elements"]
            break
        except urllib.error.HTTPError as e:
            print(f"  HTTP {e.code} — server busy, trying another mirror")
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            print(f"  {type(e).__name__} — trying another mirror")
    if els is None:
        sys.exit("All Overpass mirrors are unreachable. Try again in a few "
                 "minutes, or use the Google path instead.")

    conn = db()
    new = skipped_radio = 0
    for e in els:
        t = e.get("tags", {})
        name = t.get("name")
        site = t.get("website") or t.get("contact:website")
        if not name or not site or not site.startswith("http"):
            continue
        # OSM's studio=audio tag lumps in radio and TV. Those don't buy beats.
        if re.search(r"\b(radio|tv|televis|fm|rundfunk|funkhaus)\b", name, re.I):
            skipped_radio += 1
            continue
        row = {
            "source": "osm",
            "source_id": f"osm_{e['type']}_{e['id']}",
            "name": name,
            "category": t.get("office") or t.get("studio") or t.get("shop"),
            "biz_type": t.get("studio"),
            "country": t.get("addr:country"),
            "city": t.get("addr:city"),
            "address": ", ".join(filter(None, [
                t.get("addr:street"), t.get("addr:housenumber"),
                t.get("addr:city"), t.get("addr:postcode")])) or None,
            "website": site,
        }
        # An email already in OSM is a gift — take it and skip the web fetch.
        osm_email = t.get("contact:email") or t.get("email")
        if save(conn, row):
            new += 1
            if osm_email and "@" in osm_email:
                conn.execute(
                    "UPDATE prospects SET email=?, email_source='osm tag', "
                    "email_checked=1 WHERE source_id=?",
                    (osm_email.strip().lower(), row["source_id"]))
    conn.commit()
    got = conn.execute(
        "SELECT count(*) FROM prospects WHERE source='osm' AND email IS NOT NULL"
    ).fetchone()[0]
    conn.close()
    print(f"{new} new prospects stored ({skipped_radio} radio/TV skipped), "
          f"{got} already have an email from OSM itself")


# ── entry point ──────────────────────────────────────────────────────────────

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--osm", action="store_true",
                    help="use the free OpenStreetMap source instead of Google")
    ap.add_argument("--country", nargs="+", metavar="CC",
                    choices=sorted(CITIES), default=DEFAULT_COUNTRIES,
                    help=f"country codes (default: {' '.join(DEFAULT_COUNTRIES)}). "
                         f"CA is off by default — see the CASL note in this file.")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the planned searches without calling the API")
    args = ap.parse_args()

    if args.osm:
        run_osm(args.country)
    else:
        if "CA" in args.country:
            print("! Canada enabled. CASL is strict and relying on a directory-"
                  "sourced address is legally shaky there — see the note in "
                  "discover.py before you email anyone in this batch.\n")
        run_places(args.country, args.dry_run)

    conn = db()
    total, with_email, unchecked = conn.execute(
        "SELECT count(*), count(email), "
        "sum(CASE WHEN email_checked=0 THEN 1 ELSE 0 END) FROM prospects"
    ).fetchone()
    conn.close()
    print(f"\nprospects.db: {total} businesses | {with_email} with an email | "
          f"{unchecked or 0} still to check")
    print("Next: python enrich.py   (finds emails on their websites)")


if __name__ == "__main__":
    main()
