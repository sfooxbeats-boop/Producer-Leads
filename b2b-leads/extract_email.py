"""
Pull a business's public contact email off its own website.

This is the piece that makes the whole B2B pipeline possible, because NO maps
API gives you an email — Google Places has no email field at all (checked
2026-11-14 against the Place Details field list). What it gives you is a
website, and businesses publish a contact address on that website on purpose.
Reading it is not scraping private data; it is reading the page they built to
be read.

Design rules that matter:

  * Generic inboxes are PREFERRED over named ones (info@, contact@, booking@).
    That is not just tidiness. Under UK PECR a generic company inbox is a
    "corporate subscriber" and needs no prior consent, while a named person's
    work address counts as an individual subscriber and does. Preferring
    generic addresses keeps us on the safe side of the line by design.

  * Hard-skip the junk that litters site source: analytics, CDN, CMS vendor
    and template placeholder addresses. Without this filter you end up with a
    list of sentry.io and wixpress.com addresses.

  * Only ever fetch pages that are meant for the public, a couple per site,
    politely, with a real User-Agent and a timeout. No login, no crawling.

Usage:
    from extract_email import find_email
    find_email("https://somestudio.com")   -> ("info@somestudio.com", "contact page")
"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " \
     "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

# Pages that conventionally carry a contact address, cheapest-first.
CONTACT_PATHS = ["", "/contact", "/contact-us", "/contacts", "/about",
                 "/about-us", "/booking", "/info", "/kontakt", "/contactez-nous"]

EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}"
)

# Addresses that are never a human you want to talk to.
JUNK_SUBSTRINGS = (
    "noreply", "no-reply", "donotreply", "postmaster", "abuse@", "mailer-daemon",
    "sentry.io", "wixpress.com", "squarespace.com", "shopify.com", "godaddy",
    "example.com", "example.org", "yourdomain", "domain.com", "email.com",
    "mystore.com", "myshop", "yourstore", "yoursite", "test.com", "sentry.wixpress",
    "mysite.com", "changeme", "youremail", "your-email", "placeholder",
    "sentry-next", "cloudflare", "jquery", "googlemail.com/mail", "w3.org",
    "schema.org", "fontawesome", "bootstrapcdn", "gravatar", "wordpress.com",
    "elementor", "cdn.", "sentry", "@sentry", "wpengine",
)

# Extensions that mean the regex caught a filename, not an address.
JUNK_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css",
                 ".js", ".woff", ".woff2", ".ttf", ".eot", ".ico", ".pdf")

FREE_PROVIDERS = ("gmail.com", "googlemail.com", "hotmail.com", "hotmail.co.uk",
                  "outlook.com", "yahoo.com", "yahoo.co.uk", "icloud.com",
                  "aol.com", "live.com", "live.co.uk", "yandex.com", "gmx.de",
                  "web.de", "orange.fr", "free.fr", "wanadoo.fr", "me.com")

# Local-parts that mean "the business", not "a named employee".
GENERIC_LOCALPARTS = (
    "info", "contact", "hello", "hi", "booking", "bookings", "studio",
    "office", "admin", "enquiries", "enquiry", "inquiries", "mail", "email",
    "music", "support", "team", "general", "reception", "ar", "a&r",
    "demos", "demo", "submissions", "press", "management", "label", "sales",
)


def _fetch(url: str, timeout: int = 12) -> str | None:
    """GET a page and return its text, or None. Never raises."""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
        })
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ctype = r.headers.get("Content-Type", "")
            if "html" not in ctype and "text" not in ctype:
                return None
            # Cap the read so one enormous page can't stall the run.
            raw = r.read(600_000)
        return raw.decode("utf-8", errors="ignore")
    except (urllib.error.URLError, urllib.error.HTTPError, OSError,
            ValueError, TimeoutError):
        return None


def _is_junk(addr: str) -> bool:
    low = addr.lower()
    if any(j in low for j in JUNK_SUBSTRINGS):
        return True
    if low.endswith(JUNK_SUFFIXES):
        return True
    # A local part that is a long hex blob is a tracking address, not a person.
    local = low.split("@", 1)[0]
    if len(local) > 40:
        return True
    if re.fullmatch(r"[0-9a-f]{16,}", local):
        return True
    return False


def _score(addr: str, site_host: str) -> int:
    """Higher is better. Prefers generic inboxes on the business's own domain."""
    local, _, host = addr.lower().partition("@")
    s = 0
    if local in GENERIC_LOCALPARTS:
        s += 100                      # generic inbox: the one we actually want
    elif any(local.startswith(g) for g in GENERIC_LOCALPARTS):
        s += 60
    # On the company's own domain rather than a free provider.
    if site_host and (host == site_host or host.endswith("." + site_host)
                      or site_host.endswith("." + host)):
        s += 50
    elif host in FREE_PROVIDERS:
        s -= 20                       # still usable, just a weaker signal
    else:
        # A corporate address on a DIFFERENT domain to the site is usually a
        # third party who happens to appear on the page — the web designer, a
        # parent company, an unrelated tenant. Caught a holiday-rental address
        # on a studio's page this way during testing.
        s -= 60
    s -= min(len(local), 30) // 10    # mild preference for short local parts
    return s


def find_email(website: str, pause: float = 0.6,
               max_pages: int = 4) -> tuple[str | None, str | None]:
    """
    Look for a public contact email on this website.

    Returns (email, where_found). Both None if nothing usable turned up.
    Checks the homepage first, then conventional contact pages, and stops as
    soon as it finds a generic business inbox.
    """
    if not website:
        return None, None
    if not website.startswith(("http://", "https://")):
        website = "https://" + website

    try:
        site_host = urllib.parse.urlparse(website).netloc.lower()
    except ValueError:
        return None, None
    site_host = site_host.removeprefix("www.")
    base = website.rstrip("/")

    found: dict[str, str] = {}      # address -> page it came from
    pages_tried = 0

    for path in CONTACT_PATHS:
        if pages_tried >= max_pages:
            break
        url = base + path if path else base
        html = _fetch(url)
        pages_tried += 1
        if not html:
            continue

        # mailto: links are the most reliable signal on the page.
        for m in re.findall(r'mailto:([^"\'?>\s&]+)', html, flags=re.I):
            addr = m.strip().rstrip(".,;")
            if EMAIL_RE.fullmatch(addr) and not _is_junk(addr):
                found.setdefault(addr.lower(), path or "/")

        for addr in EMAIL_RE.findall(html):
            addr = addr.strip().rstrip(".,;")
            if not _is_junk(addr):
                found.setdefault(addr.lower(), path or "/")

        # A generic inbox is as good as it gets — stop paying for more pages.
        if any(a.split("@", 1)[0] in GENERIC_LOCALPARTS for a in found):
            break
        time.sleep(pause)

    if not found:
        return None, None

    best = max(found, key=lambda a: _score(a, site_host))
    if _score(best, site_host) < 0:
        # Nothing on the page belongs to this business. Better no lead than a
        # lead that emails a stranger.
        return None, None
    return best, found[best]


if __name__ == "__main__":
    import sys
    for site in sys.argv[1:]:
        email, where = find_email(site)
        print(f"{site:<45} -> {email or '(none)':<38} {where or ''}")
