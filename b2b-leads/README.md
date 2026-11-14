# b2b-leads — music businesses for custom beat work

A **separate** system from the Threads/Reddit lead pipeline and from the
loopgem.com store. Different audience, different offer, different channel:

| | Threads/Reddit pipeline | This (`b2b-leads/`) |
|---|---|---|
| Who | individual artists | studios, labels, production companies |
| Offer | beats off the shelf | custom beat production |
| Channel | Instagram / Reddit DM, by hand | email, automatable |
| Storage | Supabase `leads` table | local `prospects.db` (SQLite) |

It is local-first on purpose: no new credentials, no new cloud service, and a
CSV you can open in Excel. Moving it to Supabase later is easy; needing it to
work today is why it starts here.

## The core finding

**No maps API gives you an email address.** Google's Places API has no email
field at all — verified 2026-11-14 against its Place Details field list. What
it gives you is the business's `websiteUri`, and businesses publish a contact
address on their own website deliberately. So the pipeline is two steps:

```
discover.py   Google Maps / OSM   ->  business name + website
enrich.py     their own website   ->  public contact email
              ↓
              prospects.csv
```

Reading a company's published contact page is not scraping private data. We
never log in, never touch anything behind authentication, and fetch at most 4
public pages per business.

## Measured, not guessed

Everything below was tested on 2026-11-14, not estimated:

| Measurement | Result |
|---|---|
| Email found on a studio's website | **~50%** (30% once retail was mixed in) |
| OSM music studios **worldwide** | only ~2,270 |
| OSM businesses stored after filtering | 1,015 |
| …with an email | 300 |
| …actually in UK/US/CA/AU/FR | **14 of 300** |

That last row is the important one. **The free OSM source has the wrong
geography** — it is overwhelmingly German, Swiss and Eastern European. To get
the countries you asked for you need the Google path, which is free at our
volume but needs an API key.

## Setup

### Free, works right now — no key

```bash
python discover.py --osm
python enrich.py
```

Good for proving the pipeline. Wrong countries, as above.

### Google Maps — the real source

1. Go to https://console.cloud.google.com/google/maps-apis
2. Create a project, enable **Places API (New)**
3. Create an API key
4. Add it to the project `.env`:
   ```
   GOOGLE_MAPS_API_KEY=AIza...
   ```

```bash
python discover.py --dry-run            # see the plan, call nothing
python discover.py --country GB US AU   # the real run
python enrich.py
```

### Cost

Google retired the old $200 monthly credit in March 2025; free usage is now
per-SKU. `websiteUri` is an Enterprise-tier field, and asking for any
Enterprise field prices the whole call at Enterprise — **1,000 free calls per
month**.

The thing that makes 1,000 plenty: **one search returns up to 60 businesses**
(3 pages × 20). So the ceiling is roughly 1,000 × 60 — far more than needed.
`MAX_SEARCHES = 120` in `discover.py` is a hard stop well inside the free
tier, so a loop bug cannot produce a bill.

Everything else — OSM, the email extraction, the database — is $0.

## Legal position

B2B cold email is legal in the US, UK, EU and Australia, but conditionally,
and the conditions shaped the code:

- **Generic inboxes are preferred over named ones** (`info@`, `booking@`, not
  `john@`). This is not tidiness. Under UK PECR a generic company inbox is a
  *corporate subscriber* and needs no prior consent, while a named person's
  work address is an *individual subscriber* and does. `extract_email.py`
  scores generic addresses higher so we land on the safe side by default.
- **Canada is disabled by default.** CASL is the strictest of the five, with
  penalties to $10m. The "conspicuous publication" route we would rely on
  requires the address was published *by that person*, and the Federal Court
  of Appeal's CompuFinder decision found this may not hold for addresses taken
  from third-party directories — exactly our case. Enable only deliberately
  with `--country CA`, knowing that.
- **France** is fine for B2B under GDPR legitimate interest, but it is not an
  English-speaking market — write to them in French or skip it.
- Every email sent must carry a **real unsubscribe and a postal address**.
  CAN-SPAM penalties reach $53,088 *per email*.
- An unsubscribe goes into the `suppressions` table, which `enrich.py` checks
  **before** writing a draft, not before sending.

## Files

| File | Job |
|---|---|
| `discover.py` | finds businesses, stores name + website |
| `enrich.py` | visits each website, extracts the email, exports the CSV |
| `extract_email.py` | the email finder; importable and independently testable |
| `prospects.db` | SQLite: prospects + suppressions. Deduped on `source_id`. |
| `prospects.csv` | the contactable list, regenerated on every `enrich.py` run |

Both `prospects.db` and `prospects.csv` are gitignored — they hold third-party
contact data and don't belong in the repo.

## Not built yet

- Sending. Nothing in here emails anybody; it builds the list.
- Gemini-written per-business openers (the pattern already exists in
  `ingest-leads`).
- Moving storage to Supabase so the dashboard can read it.
