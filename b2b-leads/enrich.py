"""
Visit each prospect's own website and pull their public contact email.

Run after discover.py. Safe to stop and re-run — it only looks at rows it has
not checked yet, and it records the fact that it looked even when it finds
nothing, so a site is never fetched twice.

Measured hit rate on real studio websites: about 50%. The misses are sites that
hide the address behind a contact FORM, put it in an image, or load it with
JavaScript. Those are not worth chasing; there are always more businesses.

    python enrich.py                # work through everything unchecked
    python enrich.py --limit 50     # just the first 50
    python enrich.py --export       # write prospects.csv and stop
"""

from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
import time
from pathlib import Path

from extract_email import find_email

HERE = Path(__file__).parent
DB_PATH = HERE / "prospects.db"
CSV_PATH = HERE / "prospects.csv"


def connect() -> sqlite3.Connection:
    if not DB_PATH.exists():
        sys.exit("No prospects.db yet. Run discover.py first.")
    return sqlite3.connect(DB_PATH)


def suppressed(conn: sqlite3.Connection, email: str) -> bool:
    """True if this address or its whole domain is on the never-contact list."""
    domain = email.split("@", 1)[1] if "@" in email else ""
    row = conn.execute(
        "SELECT 1 FROM suppressions WHERE match=? OR match=? LIMIT 1",
        (email.lower(), domain.lower())).fetchone()
    return row is not None


def export(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        """SELECT name, email, website, category, biz_type, city, country,
                  address, status, email_source
           FROM prospects
           WHERE email IS NOT NULL AND status != 'do_not_contact'
           ORDER BY country, city, name""").fetchall()
    cols = ["name", "email", "website", "category", "biz_type", "city",
            "country", "address", "status", "email_source"]
    with open(CSV_PATH, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
    print(f"Wrote {len(rows)} contactable prospects to {CSV_PATH}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0,
                    help="stop after this many sites (0 = no limit)")
    ap.add_argument("--export", action="store_true",
                    help="just export the CSV, fetch nothing")
    ap.add_argument("--pause", type=float, default=1.0,
                    help="seconds between sites (default 1.0; be polite)")
    args = ap.parse_args()

    conn = connect()

    if args.export:
        export(conn)
        return

    q = ("SELECT id, name, website FROM prospects "
         "WHERE email_checked = 0 AND website IS NOT NULL ORDER BY id")
    todo = conn.execute(q).fetchall()
    if args.limit:
        todo = todo[:args.limit]

    if not todo:
        print("Nothing left to check.")
        export(conn)
        return

    print(f"Checking {len(todo)} websites for a public contact email...\n")
    found = dropped = 0

    for i, (pid, name, site) in enumerate(todo, 1):
        try:
            email, where = find_email(site, pause=0.4, max_pages=4)
        except KeyboardInterrupt:
            print("\nStopped. Progress is saved — just run it again.")
            break
        except Exception as e:                      # one bad site must not end the run
            print(f"  {i:>4}. {name[:32]:<32} ! {type(e).__name__}")
            conn.execute("UPDATE prospects SET email_checked=1 WHERE id=?", (pid,))
            conn.commit()
            continue

        if email and suppressed(conn, email):
            conn.execute(
                "UPDATE prospects SET email_checked=1, status='do_not_contact' "
                "WHERE id=?", (pid,))
            dropped += 1
            print(f"  {i:>4}. {name[:32]:<32} suppressed")
        elif email:
            conn.execute(
                "UPDATE prospects SET email=?, email_source=?, email_checked=1 "
                "WHERE id=?", (email, where, pid))
            found += 1
            print(f"  {i:>4}. {name[:32]:<32} {email}")
        else:
            conn.execute("UPDATE prospects SET email_checked=1 WHERE id=?", (pid,))
            print(f"  {i:>4}. {name[:32]:<32} -")

        conn.commit()
        time.sleep(args.pause)

    pct = 100 * found // max(len(todo), 1)
    print(f"\nFound {found} emails from {len(todo)} sites ({pct}%)"
          + (f", {dropped} suppressed" if dropped else ""))
    export(conn)
    conn.close()


if __name__ == "__main__":
    main()
