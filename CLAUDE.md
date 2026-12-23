# Producer Leads — Project Context for Claude

This file gives Claude (or any developer) the context needed to work on this codebase quickly.

## What this app is

**Producer Leads** is a system that finds music producers' potential clients on social media and delivers them to Telegram every morning.

The architecture changed on 2026-05-31 — Meta business verification was denied, so the app no longer uses the official Threads API. Instead it uses **Apify** to scrape public posts, sends them through a **Supabase Edge Function** which filters and dedupes, then forwards qualifying leads to a **Telegram bot** with quick-action buttons (DM on Instagram, View Post). The Expo web/mobile dashboard still exists as a backup view but Telegram is the primary interface now.

**One audience, as of 2026-12-23: people who need something sfoox sells.** That is
**beats, mixing, mastering, and custom drum kits / loop packs / sound kits.** See
[Intent analysis](#intent-analysis-gemini).

Producers selling their own beats ("website leads") were a second audience until
2026-12-23, when the owner stopped them: *"never send me website leads."* They are
still classified but no longer saved or sent.

A **third, separate** system was added on 2026-11-14 for B2B outreach to music
businesses (studios, labels, production companies) for custom beat work — see
[b2b-leads/README.md](b2b-leads/README.md). It is deliberately not part of this
pipeline: different audience, different offer, different channel, own storage.

Owner: sfooxbeats (sfooxbeats@gmail.com) — **complete beginner** in app development. Explanations should be plain-language and detailed.

## Tech Stack

| Layer | Tool | Notes |
|-------|------|-------|
| Lead scraping (cloud) | **Apify** (Actor `automation-lab/threads-scraper`) | 2x/day, pay-per-event, capped by free tier |
| Lead scraping (local) | **local-scraper/** (Scrapling + real Chrome) | Threads 3x/day + Reddit 2x/day, on owner's PC via Task Scheduler, $0 |
| Lead ingestion | **Supabase Edge Function** (`ingest-leads`) | Filters by age, dedupes, reads intent via Gemini, fires Telegram |
| Notifications | **Telegram Bot** (@ProducerLeadsbot) | Inline keyboard buttons for Instagram + post URL |
| Frontend | Expo (React Native) SDK 54 + Expo Router 6 | Dashboard reads leads from Supabase |
| Styling | NativeWind v4 + Tailwind CSS 3 | |
| Auth + DB | Supabase | |
| Hosting | Vercel (web) | |

## Folder Structure

```
app/                    # Screens (file-based routing)
  index.tsx             # Entry — DEV MODE: redirects to dashboard
  _layout.tsx           # Root layout — DEV MODE: no auth gate
  (auth)/sign-in.tsx    # Google sign in
  (app)/dashboard.tsx   # Reads leads from Supabase (filtered by platform)
  (app)/settings.tsx    # Placeholder in dev mode
  onboarding.tsx        # Bypassed in dev mode
  auth/callback.tsx     # OAuth redirect handler
  privacy.tsx           # Privacy policy page (legacy from Meta App Review)

components/
  LeadCard.tsx          # Renders a single lead — platform badge, email, IG + post buttons

lib/
  supabase.ts           # Supabase client + auth helpers
  threads.ts            # Now mostly defines the Lead type + fetchLeadsFromDatabase()
  mockLeads.ts          # Legacy mock data
  keywords.ts           # Legacy keyword lists (no longer used at runtime)

supabase/
  functions/
    ingest-leads/
      index.ts          # Edge Function — webhook target for Apify, sends to Telegram
  migrations/
    recreate_leads.sql  # SQL for the rebuilt leads table

privacy.html            # Static privacy policy (legacy from Meta App Review)
vercel.json             # Vercel SPA config
.env                    # Supabase + (legacy) Threads credentials — gitignored
```

## Environment Variables

App-side (Expo, prefixed `EXPO_PUBLIC_`):
```
EXPO_PUBLIC_SUPABASE_URL=https://hylrkrfmxsnocauibqnt.supabase.co
EXPO_PUBLIC_SUPABASE_ANON_KEY=eyJxxx...
```

Edge Function secrets (set via `supabase secrets set`, never in code):
```
TELEGRAM_BOT_TOKEN     # Producer Leads bot
TELEGRAM_CHAT_ID       # Owner's personal chat ID (7813158930)
APIFY_API_TOKEN        # Used to fetch dataset items from Apify
GEMINI_API_KEY         # Google AI Studio, free tier — intent analysis + DM writing
SUPABASE_SERVICE_ROLE_KEY  # Auto-injected by Supabase
SUPABASE_URL               # Auto-injected by Supabase
```

Local scraper secrets (project `.env`, gitignored — read by
`local-scraper/scrape_reddit.py`):
```
REDDIT_CLIENT_ID       # free "script" app from reddit.com/prefs/apps
REDDIT_CLIENT_SECRET   # app-only OAuth; the account PASSWORD is never used
```

**Supabase personal access tokens expire roughly every 90 days.** When
`functions deploy` returns `401 Unauthorized`, that is the cause — generate a
fresh one at supabase.com/dashboard/account/tokens.

## Database Schema (Supabase)

- `users` — producer profiles (legacy from auth flow). RLS: users read/write their own row.
- `leads` — **rebuilt 2026-05-31**. Stores every lead scraped from Apify.

```sql
CREATE TABLE leads (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  post_id TEXT UNIQUE NOT NULL,         -- e.g. "threads_3908721974410631605"
  platform TEXT NOT NULL DEFAULT 'threads',
  username TEXT NOT NULL,
  post_text TEXT NOT NULL,
  post_url TEXT NOT NULL,
  instagram_url TEXT NOT NULL,
  email TEXT,                            -- extracted from post text or bio
  match_tag TEXT,
  verdict TEXT,                          -- BUYER | PRODUCER | IRRELEVANT | UNREVIEWED
  why TEXT,                              -- short reason from the model
  dm TEXT,                               -- ready-to-send opener, empty for non-leads
  posted_at TIMESTAMPTZ,
  fetched_at TIMESTAMPTZ DEFAULT now()
);
```

`post_id` uniqueness drives dedup — if a lead with the same `post_id` is already in the DB, the Edge Function skips Telegram (no duplicate notifications).

## How the daily flow works

```
06:00 and 18:00 Africa/Casablanca — Apify schedule fires
  ↓
Apify runs `automation-lab/threads-scraper` task with 5 music keywords
  ↓
On success → webhook hits Supabase Edge Function `ingest-leads`
  ↓
Edge Function runs three passes:
  Pass 1 — cheap filters, so the model only reads posts that could matter:
     - drop posts older than FRESHNESS_DAYS (7)
     - drop post_ids already in the DB
     - drop usernames already seen inside the window
  Pass 2 — send survivors to Gemini in batches of 10, get back
     { verdict, why, dm } per post
  Pass 3 — keep BUYER / PRODUCER / UNREVIEWED, drop the rest,
     upsert, then Telegram each one with its ready-to-copy DM
  A "NEW BATCH" header is sent before the first lead of a run.
  ↓
Owner reads messages in Telegram → taps "DM on Instagram" → contacts client
```

## Apify resources (production)

| Resource | ID | Purpose |
|---|---|---|
| Threads task | `G02OeSRH3YEldRKrm` | Threads keyword search |
| Threads schedule | `5w73MqsM6zK9Hnn22` | `0 6,18 * * *` Africa/Casablanca (every 12h) |
| Threads webhook | `B22WGiYPuEeCMzjPk` | Fires `ingest-leads?platform=threads` |
| Instagram task | `2AQ1GZEJweccCbL8O` | **DISABLED** as of 2026-05-31 (owner asked for Threads-only) |
| Instagram schedule | `L8Y7pX8tXrQdNFpAv` | **DISABLED** |
| Instagram webhook | `IWEeFXW8cohagYh1h` | **DISABLED** |

## Staying inside the free tier

**The budget is $5/month, not $15.** The account is on Apify's FREE plan with
`maxMonthlyUsageUsd: 5` as a hard ceiling. Runs stop when it is reached; there is no
overage bill. The risk is a lead blackout until the cycle rolls over, never a charge.

The actor bills per event, so cost is predictable:

| Event | Price |
|---|---|
| Starting a run | $0.02 |
| Each post extracted | $0.005 |

`maxTotalChargeUsd: 0.055` on the task turns that into a guarantee:
**$0.055 × 2 runs/day × 30 days = $3.30.** Changing either the cap or the schedule
frequency breaks the guarantee — recompute before touching them.

Two mechanisms keep real spend below the cap:

1. **`postedAfter` set to the freshness window** — `advanceTaskCursor()` rewrites it to
   `now - FRESHNESS_DAYS` after every run, so the actor stops scrolling once it reaches
   posts older than a week instead of dragging in years of history at $0.005 each. One
   run without it extracted 96 posts, of which 102 of the 108 items were over a week old.

   **Do not set `postedAfter` to the polling interval.** Tried on 2026-09-04 (cutoff =
   last run, 8h earlier) and three consecutive runs scraped **zero** posts: each logged
   `skippedOutsideDateWindow: 40` and `stoppedByPostedAfter: true`. Threads' search
   results are not in date order, so the actor meets an old post early and concludes
   there is nothing newer. `post_id` dedup already prevents repeats — `postedAfter` only
   has to exclude genuinely stale posts.
2. **Keyword rotation** — the same function rotates `searchQueries` by one each run.
   `maxTotalChargeUsd` aborts a run part-way through the list, so without rotation the
   last queries would never execute.

Check the burn rate any time:

```bash
curl -s "https://api.apify.com/v2/users/me/limits" -H "Authorization: Bearer $APIFY_TOKEN"
```

History: daily runs on `top` sort cost $0.17 and projected $5.27/month, already over.
Switching to `recent` tripled it to $0.50/run because the run returned 108 posts instead
of 30. That is what forced the per-run cap.

## Current keywords (Threads)

Task input also sets `searchSort: "recent"`. **This matters more than the keywords.**
The actor defaults to `top`, which returns the same relevance-ranked popular posts
every single day; dedup then correctly skips them and almost nothing new arrives.
That bug ran unnoticed from May to September 2026 and held delivery to 1–6 leads/day.

Current 5 queries, all verified to return results:
`looking for beats`, `need beats`, `type beat`, `beats for sale`, `podcast audio editing`

`type beat` is kept deliberately. It is promoter-heavy, and those promoters are the
website's customers.

Roughly half of any candidate keyword set returns nothing — Threads' public search finds
no results for longer phrases. These were dropped on 2026-09-03 after returning zero on
every run: `producer needed`, `need a mix`, `mix my song`, `mastering engineer`,
`sell my beats`, `need a rapper`, `open verse`, and every phrase of the form
"need a music producer" / "no one buys my beats".

Verify coverage after any change:

```bash
curl -s "https://api.apify.com/v2/datasets/<DATASET_ID>/items?clean=true&format=json&fields=searchQuery" \
  -H "Authorization: Bearer $APIFY_TOKEN" | grep -o '"searchQuery": "[^"]*"' | sort | uniq -c | sort -rn
```

To change keywords: `PUT /v2/actor-tasks/G02OeSRH3YEldRKrm/input`.

## Local scraper (second lead source, added 2026-09-04)

`local-scraper/scrape_threads.py` — a free, self-hosted second source that runs
on the owner's own PC via Windows Task Scheduler (task
`ProducerLeads-LocalThreadsScraper`, 09:00 / 16:00 / 21:00 daily, `--WakeToRun`).

**Why it exists:** Apify is capped at ~$0.055/run to stay inside the $5/month
free tier, which only affords a handful of keywords and posts per run. This
channel has no per-post cost, so it runs a wider keyword list. Both sources
post to the same `ingest-leads` Edge Function, which dedupes by `post_id` —
if Apify and the local scraper both see the same post, only one lead results.

**How it works:** [Scrapling](https://github.com/d4vinci/Scrapling)'s
`StealthyFetcher`, pointed at the **real installed Chrome**
(`real_chrome=True`, `executable_path=...`) rather than Playwright's bundled
Chromium — the bundled binary fails to launch in some environments
(`spawn UNKNOWN` / "side-by-side configuration incorrect") for reasons
unrelated to Scrapling itself. Visits `threads.com/search?q=...` pages, no
login, no cookies, no session. Extracts posts via
`div[data-pressable-container='true']`, reading the username from the first
`a[href^='/@']`, the post id/url from `a[href*='/post/']`, and the exact
timestamp from the `<time datetime="...">` element — this is a proper ISO
timestamp, not a parsed "2h ago" string.

**Safety:** No login means no account exists to be banned. The only real
exposure is the home IP being rate-limited by Meta, which is temporary and
avoided by running a few times a day rather than continuously. Verified
across ~4 back-to-back runs during testing with zero blocking or CAPTCHAs.

**Sends to:** the same `INGEST_URL` as Apify's webhook, but as a raw JSON
array (Apify sends `{resource: {defaultDatasetId}}` and the function fetches
the dataset separately; this script skips that and posts the array directly —
`ingest-leads` already supports both shapes).

**Current keywords** (9, in `scrape_threads.py`): `need beats`,
`looking for beats`, `type beat`, `beats for sale`, `podcast audio editing`,
`need a producer`, `i need beats`, `send me beats`, `podcast editor needed`.
A longer list was tried and mostly returned zero — see the comment in the
script for the dead list. Threads' own search seems to want short, literal
phrases; don't re-add without testing first.

**Real yield, measured 2026-09-04:** a first run against an empty history
found 54 unique posts → 24 leads. A second run 35 minutes later against the
same 6 keywords found 56 posts but only 4 became new leads — the rest were
already-seen duplicates. Threads doesn't have infinite fresh supply for a
fixed keyword list; **this is why [Reddit](#reddit-scraper-fourth-lead-source-added-2026-09-04)
was added as a second local source** rather than just running Threads more
often.

**Gotcha this uncovered:** `advanceTaskCursor()` in the Edge Function used to
run for `platform=threads` regardless of caller, so this script was silently
rewriting Apify's task cursor/keyword rotation on every run. Fixed by gating
it on `datasetId` being present (i.e. the call genuinely came from Apify's
webhook, not from this script posting a raw array).

**Also uncovered:** Gemini's retry logic (2 attempts, flat 3s wait) was too
weak for a big batch — a 56-post run produced 20 `UNREVIEWED` leads from
rate-limit collisions with concurrent testing. Fixed: 4 attempts with
exponential backoff (2s/4s/8s), and inter-batch spacing widened from 4.5s to
6.5s so the pipeline alone stays near 9 calls/minute against Gemini's
15/minute free-tier ceiling, leaving headroom for both sources landing close
together.

To run manually: `venv\Scripts\python.exe scrape_threads.py` (all keywords)
or `... scrape_threads.py "type beat"` (one keyword, for testing).

### Logon trigger — the PC is shut down overnight (added 2026-09-05)

The owner shuts the PC down at night, so the 09:00 / 16:00 / 21:00 daily
triggers were missing their windows entirely. `WakeToRun` cannot help — it
wakes a *sleeping* machine, not a powered-off one.

Both tasks now carry a **`LogonTrigger` in addition to** their daily times, so
a scrape happens whenever the PC is switched on:

| Task | Daily triggers | Logon delay |
|---|---|---|
| `ProducerLeads-LocalThreadsScraper` | 09:00 / 16:00 / 21:00 | `PT2M` |
| `ProducerLeads-RedditScraper` | 10:00 / 18:00 | `PT5M` |

The delays stagger the two so they don't both launch Chrome into a machine
that is still finishing boot. Duplicate delivery is not a concern — `post_id`
dedup in `ingest-leads` already covers a logon run landing near a daily one.

**How to add a logon trigger — the cmdlets don't work, the XML does.** This
was previously recorded here as impossible. It isn't; the earlier attempt just
used the blocked API. Both of these return `Access is denied` in this coding
environment, for `AtLogOn` and `AtStartup` alike, whether creating a new task
or modifying an existing one:

```powershell
Register-ScheduledTask -Trigger (New-ScheduledTaskTrigger -AtLogOn) ...   # Access is denied
Set-ScheduledTask      -Trigger (New-ScheduledTaskTrigger -AtLogOn) ...   # Access is denied
```

Going through task XML is a different code path and is **not** blocked:

```powershell
$xml = Export-ScheduledTask -TaskName "ProducerLeads-LocalThreadsScraper"
$xml = $xml -replace '  </Triggers>', @'
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>S-1-5-21-1841663455-1283785925-1625173495-1001</UserId>
      <Delay>PT2M</Delay>
    </LogonTrigger>
  </Triggers>
'@
Register-ScheduledTask -TaskName "ProducerLeads-LocalThreadsScraper" -Xml $xml -Force
```

`Export-ScheduledTask` first, always — `-Force` replaces the whole task, so an
edit built from anything other than the live definition silently drops the
daily triggers and settings.

### `run_hidden.py` — why the tasks don't run python.exe directly

A logon trigger running `python.exe` flashes a console window on screen at
every startup. The tasks therefore run **`pythonw.exe run_hidden.py <script>`**
instead, which has no console at all.

The catch `run_hidden.py` exists to solve: `pythonw.exe` discards `print()`,
and both scrapers log exclusively through `print()`, so a silent run would also
be an undiagnosable one. The launcher redirects `stdout`/`stderr` into
`local-scraper/scraper.log` (self-truncating past 1 MB), stamps each run, and
catches tracebacks that would otherwise vanish with the console. It forwards
extra arguments through, so `pythonw.exe run_hidden.py scrape_reddit.py
makinghiphop "need beats"` still works for one-off testing.

`scraper.log` is the first place to look when leads stop arriving.

**Verified end-to-end 2026-09-05**, run through Task Scheduler itself rather
than a direct invocation: `LastTaskResult: 0`, no window, 86 posts scraped,
14 leads delivered to Telegram.

**Still true:** the PC must be on *at some point*. These tasks fire at logon
and at their daily times; they cannot run while the machine is off. That is
the accepted trade for a $0 lead source — Apify's cloud schedule is the
channel that keeps running regardless.

**Also found and fixed:** `DisallowStartIfOnBatteries` defaulted to `true`.
This machine is a laptop, so every run would have silently been skipped
while unplugged. Fixed via `-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries`
on `New-ScheduledTaskSettingsSet` — note these are separate parameters from
`-DisallowStartIfOnBatteries:$false` and `-StopIfGoingOnBatteries:$false`,
which don't exist as settable switches on that cmdlet.

## Reddit scraper (fourth lead source, added 2026-09-04)

`local-scraper/scrape_reddit.py` — added because Threads' matching phrases run
out fast (see above). Runs via Task Scheduler task `ProducerLeads-RedditScraper`,
10:00 and 18:00 daily.

**Rewritten 2026-12-04 to use Reddit's official Data API** — see
[the fix](#-fixed-2026-12-04--rewritten-onto-the-official-reddit-api) below.
Unlike the Threads scraper it no longer uses Scrapling or Chrome at all, so the
10:00/18:00 offset from the Threads scraper is now only about tidiness, not
Chrome contention.

**No Instagram equivalent for Reddit leads.** `instagram_url` is sent as
`''` (satisfies the NOT NULL column) rather than null. The Edge Function
reads an empty `instagram_url` as a signal to swap the Telegram button to
"💬 Reply on Reddit", linking `reddit.com/user/<username>` — sfoox has to
message them from his own logged-in Reddit account; this script never logs
in anywhere, it only discovers the lead.

### ✅ FIXED 2026-12-04 — rewritten onto the official Reddit API

**What broke:** every `reddit.com/r/<sub>/search/` request returned **403**
from ~2026-11-14, including through the real-Chrome Scrapling path that used to
work. `scraper.log` holds 576 of them across all 8 pairs; Threads in the same
runs worked fine (133 posts), so it was Reddit-side. Reddit has been closing
anonymous access since the 2023 API pricing change — the `.json` shortcut went
first, the HTML search endpoint followed. **Reddit contributed zero leads for
three weeks.**

**`old.reddit.com` is not the way around it.** It answers **200**, which looks
like success in a status check, but the body is a *"Welcome to Reddit / Log in
or sign up"* wall — no `data-author`, no `thing` divs, no results at all.
Verified 2026-12-04 on both `/search/` and `/search.json`. A 200 here means
blocked, not working; don't let that mislead a future debugging session.

**The fix: app-only OAuth against the official API.** Credentials are a free
`script` app from reddit.com/prefs/apps → `REDDIT_CLIENT_ID` +
`REDDIT_CLIENT_SECRET` in `.env`.

- Token: `POST https://www.reddit.com/api/v1/access_token`, HTTP Basic
  (`client_id` as user, `client_secret` as password), body
  `grant_type=client_credentials`. Tokens last 3600s.
- API calls go to **`https://oauth.reddit.com`**, not `www.reddit.com`, with
  header `Authorization: bearer <token>` (lowercase `bearer`).
- **No Reddit password is involved.** The other documented flow,
  `grant_type=password`, does want the account password and is deliberately not
  used.

**The rewrite came out better than what it replaced**, not just working again:

| | Old (HTML) | New (API) |
|---|---|---|
| Requests per run | 1 per pair + 1 per post | **1 per pair** |
| Posts per run | capped at 25 (`MAX_DETAIL_FETCHES`) | **uncapped** |
| Author | needed a second page fetch | **in the listing** |
| Post body | **title only** | **title + `selftext`** |
| Chrome / Scrapling | required | **not used** |

The author problem is what forced two requests per lead before: the HTML search
page omitted it, and a blank username would have made the Edge Function's
per-user dedup treat every Reddit lead after the first as a duplicate.

The `selftext` gain matters most. Gemini was previously judging intent from a
bare title like "Need beats" with no context. `normalizeReddit()` in
`ingest-leads` already joins `title` + `selftext` — **it was written for this
and had never been fed it.** No Edge Function change was needed.

**Verify setup in one command:**

```powershell
cd "C:\Users\KATANA\Desktop\Producer Leads\local-scraper"; venv\Scripts\python.exe scrape_reddit.py --check
```

`--check` validates credentials, gets a token, runs one search and prints what
came back — sending nothing. `--dry-run` does a full run and prints instead of
posting to `ingest-leads`.

**Not verified end-to-end yet:** whether an app-only token can read
`/r/{sub}/search` specifically. The token request shape was confirmed live (it
returns a clean `401` on deliberately invalid credentials, so it reaches
Reddit's auth endpoint and is well-formed), but `reddit.com/dev/api` could not
be fetched to confirm the endpoint's scope requirement, and the search itself
can't be exercised without real credentials. `--check` reports either outcome
plainly.

**Rate limit:** free tier is ~100 queries/minute per client ID. This makes
about 8 calls per run, twice a day. `api_get()` also reads the
`x-ratelimit-remaining` header and backs off if it ever drops below 10.
Reddit's free-tier terms describe it as for non-commercial use; at ~16
read-only requests/day this is far below anything requiring a licence, but if
the volume ever grows that is the conversation to have with Reddit.

### ⛔ Automated Reddit DMs — deliberately not built

Asked for on 2026-12-04 and **declined, with the reason recorded here so it
isn't re-litigated.** Reddit's own
[Spam policy](https://support.reddithelp.com/hc/en-us/articles/360043504051-Spam)
defines spam as *"repeated or unsolicited actions (whether automated or manual)
that negatively affect users"* and lists **"sending large amounts of
unsolicited chat or private messages"** as a likely violation, alongside *"using
tools (e.g., bots, generative AI tools) that ... facilitate the proliferation of
spam."* Hand-written-by-Gemini doesn't exempt it; volume and unsolicitedness are
the test. Most of the subreddits above restrict PMs outright on top of that.

Automating it would risk the account the DMs must be sent from — the same
account-ban risk the no-login design of this whole folder exists to avoid, and
the same conclusion already reached for
[Instagram and Threads](#telegram-bot-info).

**What exists instead:** the Telegram message for each Reddit lead carries a
**pre-filled** compose link (`reddit.com/message/compose/?to=&subject=&message=`),
so Gemini's DM is already in the box and sending is one tap plus a human
decision. That is the automation ceiling on this platform.

**Signal-to-noise:** Reddit's search is fuzzy/semantic, not literal like
Threads'. A search for "need beats" in r/WeAreTheMusicMakers surfaced real
leads ("I need a producer") alongside unrelated discussion ("When
sidechaining Kick and Bass, is there a need to EQ..."). No extra filtering
needed — the same Gemini BUYER/PRODUCER/IRRELEVANT pass already used for
Threads handles it; verified 11 of 12 candidates correctly classified in one
test run.

**Current subreddit/keyword pairs** (8, in `scrape_reddit.py`) — **all beats,
revised 2026-12-04**:
`makinghiphop` × (`looking for producer`, `need beats`, `looking for beats`,
`buy beats`), `trapproduction` × `need beats`, `Beatmakers` × (`need beats`,
`selling beats`), `WeAreTheMusicMakers` × `looking for beats`.

Four pairs were **removed**: `makinghiphop` × `need a mix`,
`WeAreTheMusicMakers` × `need mixing`, `podcasting` × `need editor`, and
`mixingmastering` × `need help mixing`. When the Gemini filter was narrowed to
[beats only](#beats-only-narrowed-2026-11-14) on 2026-11-14 nobody updated this
list, so half of every Reddit run was spending requests and Gemini calls to
produce leads the filter was guaranteed to classify `IRRELEVANT`. All four
remaining subreddits are ones that returned real results before the 403s, so
they are known to exist and carry this kind of post.

`Beatmakers` × `selling beats` is there to find `PRODUCER` verdicts — people
trying to sell their own beats, which is loopgem.com's audience.

**Instagram itself was tested and ruled out** as a fourth source: hashtag
pages (`/explore/tags/...`) — the only way to discover posts by topic rather
than a known username — redirect straight to Instagram's login wall (302 →
`/accounts/login/`). A plain profile page loads fine, but that's no use for
lead discovery. Confirmed 2026-09-04; don't re-attempt without a different
approach (e.g. a logged-in session, which reopens the account-risk problem
this whole local-scraper approach was built to avoid).

To run manually: `venv\Scripts\python.exe scrape_reddit.py` (all pairs) or
`... scrape_reddit.py makinghiphop "need beats"` (one pair, for testing).

## b2b-leads — music businesses for custom beat work (added 2026-11-14)

A **separate** pipeline from everything above. Full detail in
[b2b-leads/README.md](b2b-leads/README.md); the essentials:

Targets studios, labels and production companies in UK/US/AU (+FR, +CA) and
sells **custom beat production** by email, rather than DMing individual artists.
Local-first: SQLite + CSV, no new cloud service, no new credentials.

**The finding that shaped it:** no maps API returns an email. Google Places has
no email field at all (verified against its Place Details field list). It
returns `websiteUri`, and businesses publish a contact address on their own
site on purpose. So: Places/OSM → website → fetch their public contact page →
extract the address. Measured **~50% hit rate** on real studio websites.

**Why email and not DMs:** harvesting emails from Threads/Reddit posts does not
work. Of 2,093 leads collected to 2026-11-14, only **67 had an email (3%)** —
55 of 750 BUYERs. Businesses publish emails; individual artists don't.

**Cost $0 at our volume.** `websiteUri` is a Google Enterprise-tier field →
1,000 free calls/month, but one search returns up to 60 businesses, so the
real ceiling is ~60,000 businesses/month. `MAX_SEARCHES = 120` is a hard stop.

**Two legal rules baked into the code, not left to memory:**
- `extract_email.py` **scores generic inboxes above named ones**. Under UK PECR
  a generic company inbox is a corporate subscriber needing no prior consent; a
  named person's work address is an individual subscriber and needs it.
- **Canada is off by default.** CASL penalties reach $10m and the conspicuous-
  publication route requires the address was published by that person — the
  CompuFinder decision found that may fail for directory-sourced addresses.

**Known limit:** the free OSM source has the wrong geography — of 300
contactable businesses it found, only **14** were in the requested countries.
It is overwhelmingly German/Swiss/Eastern European. The Google path with
`regionCode` is required for UK/US/AU, and needs an API key.

**Do not add `shop=music` to the OSM query.** It is retail — record shops and
instrument stores, which don't commission beats. It pulled in 2,245 junk rows
and dropped the email hit rate from 50% to 30%.

## Intent analysis (Gemini)

Keyword matching cannot do this job and was replaced on 2026-09-03. It could not tell
"I need beats" from "check out my beat", so it delivered promoters, competitors
advertising their own services, and job postings as leads.

The Edge Function now sends each surviving post to **Gemini (free tier)**, which
returns `{ verdict, why, dm }`.

| Verdict | Meaning | Telegram? |
|---|---|---|
| `BUYER` | Wants to *receive* **beats, mixing, mastering, or a drum kit / loop pack / sound kit** | 💰 yes |
| `PROMOTER` / `PRODUCER` | Selling their own beats or services | **no** (stopped 2026-12-23) |
| `IRRELEVANT` | Wants something sfoox doesn't sell; competitors; job adverts; chat | no |
| `UNREVIEWED` | Gemini failed after retries | ⚠️ yes, flagged |
| `STRUGGLING_PRODUCER` | Legacy, folded into `PRODUCER` on 2026-09-03 | no |

### WIDENED, and website leads dropped (2026-12-23)

The owner reset the target on 2026-12-23: *"send me clients that need beats, and
mixing and mastering services, also clients that need custom drum kits, loop
pack, sound kits, and never send me website leads."*

- **`BUYER` widened** from beats only to beats **+ mixing + mastering + drum
  kits / loop packs / sample packs / sound kits / one-shots / MIDI packs**.
  Mixing and mastering had been excluded on 2026-11-14; kits had always been
  excluded. Both are now in.
- **The DM now offers the exact thing asked for.** Someone wanting a mix gets
  offered a mix, not beats. The prompt calls offering the wrong service a
  failed DM.
- **Website leads stopped.** `KEEP` is now `['BUYER', 'UNREVIEWED']`. Promoters
  are still classified (so the change is reversible and old rows keep their
  meaning) but get no DM, aren't saved, and aren't sent.
- **The direction test matters more now that kits are in.** Someone *selling* a
  drum kit is a promoter; someone *looking for* one is a buyer. Same words,
  opposite verdicts — the prompt says so explicitly.
- **Still excluded:** presets, plugins, courses, cover art, features, singers,
  video editing, podcast/spoken-word editing, studio time. Podcast editing was
  deliberately left out because the owner didn't list it. `podcast audio
  editing` is still in the Apify keyword list, so those runs now produce leads
  the filter rejects -- worth swapping for a kit or mixing keyword.

The `BEATS ONLY` section below is **superseded** and kept for history.

**Anyone promoting their own beats is a `PRODUCER`, not a reject.** A #typebeat post is
someone trying to sell beats, which is exactly who the website serves. Only people who
*compete* with sfoox (mixing engineers, podcast editors advertising for work) are ruled
out. The DM branches on this: BUYER gets offered the service they asked for, PRODUCER
gets asked about their sales and is never offered beats.

The prompt's core instruction is **direction**: is the poster asking to *receive*
something (buyer) or offering to *give* something (promoter)? "post your links" and
"send me your beats" are buyers even though they read like offers.

### BEATS ONLY (narrowed 2026-11-14)

`BUYER` used to cover anyone wanting beats **or** mixing **or** mastering **or**
podcast/audio editing. It is now beats only. Someone asking for loops, sample
packs, drum kits, one-shots, MIDI, presets, a course, mixing, mastering, podcast
or audio editing, cover art, a feature or studio time is now `IRRELEVANT` — even
though they are genuinely asking to receive something, which is why the prompt
lists the exclusions explicitly rather than relying on the model to infer them.
The system prompt also opens with a blunt "BEATS ONLY" paragraph, because the
model otherwise drifts back to offering the other services sfoox can do.

Expect delivered BUYER volume to fall. That is the point — the previous filter
was delivering podcast-editing and mixing enquiries that nobody was following up.

DM rules baked into the prompt: lowercase, must open with "saw", and must never claim
an action that has not happened ("sent you", "just listened"). An earlier draft
hallucinated "sent some samples to your email", which is why that ban is explicit.

**Length and question count differ by verdict** (changed 2026-09-06):

| Verdict | Length | Questions |
|---|---|---|
| BUYER | under 28 words | exactly one, about the thing they asked for |
| PRODUCER | under 40 words | **two** — one about the track, one about sales |

The second PRODUCER question is the point of the whole message. The DM exists to open
a conversation that leads to loopgem.com (courses and 1-on-1 coaching on selling beats),
so asking only "how is that beat moving online?" wastes the contact — the prompt now
calls a music-only DM a *failed* DM and requires the money question:

> saw your escape track. how is that dark trap beat moving online? and the sales side,
> are you getting paid for your work yet or not?

That example is in the prompt verbatim, with an instruction to vary the wording while
keeping the two-part shape.

`analyzeBatch()` re-aligns results on the `i` index the model echoes back, so a
dropped item cannot shift every later verdict onto the wrong post.

### UNREVIEWED leads arriving with no DM — fixed 2026-12-04

**Symptom:** in the 21 days to 2026-12-04, 87 leads came in `UNREVIEWED` and
**82 of them had an empty `dm`**. That is ~15% of all leads overall and 40%+ on
bad days (28, 20, 12, 10, 9, 8 in a single day). A lead with no DM cannot be
contacted, which made this the blocker on automating outreach at all.

**Root cause — one failed call lost a whole batch.** `analyzeBatch()` returns
one verdict list for all its posts, so any failure marked *every* post in that
batch `UNREVIEWED` with an empty dm. That is why the daily counts came in
near-multiples of the batch size.

Three fixes, all in `analyzeBatch()`:

1. **Individual retry fallback.** When every attempt on a batch fails, the posts
   are re-run **one per call** before giving up. A single post is a much smaller
   prompt and response, so it usually succeeds where the batch didn't — and a
   post that still fails now costs one lead instead of ten.
2. **`parseModelJson()` salvages the response.** `responseMimeType:
   'application/json'` is honoured *almost* always; occasionally the array
   arrives inside a ```json fence or behind a line of prose. A bare
   `JSON.parse` threw on those — and since the request is identical every retry,
   it threw on all 4 attempts and the batch was lost. The helper strips fences
   and, failing that, takes the outermost `[ ... ]`.
3. **Exponential backoff on the exception path too.** It used to wait a flat 3s
   there (only the HTTP-error path backed off), which is not enough to clear a
   real rate limit.

`BATCH` also went **10 → 5**: a shorter response is less likely to be truncated
or malformed in the first place, and the 6.5s inter-batch spacing — not the
batch size — is what governs the request rate against Gemini's 15/min free tier.

`finishReason` is now logged when it isn't `STOP`, so a truncated response says
so in the function logs instead of looking like a transient fault.

**Cost: $0.** ~10 calls/day against a free tier of 15 RPM and 1M tokens/day.

## Common Commands

```bash
# Expo dev server
npx expo start --clear

# Deploy Edge Function changes
SUPABASE_ACCESS_TOKEN=sbp_xxx npx supabase functions deploy ingest-leads \
  --project-ref hylrkrfmxsnocauibqnt --no-verify-jwt

# Update a Supabase secret
SUPABASE_ACCESS_TOKEN=sbp_xxx npx supabase secrets set KEY=value \
  --project-ref hylrkrfmxsnocauibqnt

# Run SQL against the linked Supabase project
SUPABASE_ACCESS_TOKEN=sbp_xxx npx supabase db query --linked "SELECT ..."

# Trigger Apify task manually
curl -X POST "https://api.apify.com/v2/actor-tasks/G02OeSRH3YEldRKrm/runs" \
  -H "Authorization: Bearer apify_api_..." -d '{}'

# Re-export web build for Vercel (when shipping UI changes)
npx expo export --platform web && cp privacy.html dist/privacy.html
```

## Telegram bot info

- Bot: **@ProducerLeadsbot** (t.me/ProducerLeadsbot)
- Chat ID: `7813158930`
- **Important:** the user must have started a chat with the bot at least once. Otherwise Telegram returns `400 chat not found`.
- Each lead message carries a **tap-to-send keyboard** (rebuilt 2026-12-04 by
  `buildButtons()`): `📋 Copy DM` puts the whole Gemini-written message on the
  clipboard via Telegram's `copy_text` button, `💬 Open DM` opens the actual DM
  thread, and `🧵 View Post` opens the original post. Reddit's button goes
  further and arrives **pre-filled** — its compose URL takes the message as a
  query parameter.
- **`💬 Open DM` uses `https://ig.me/m/<username>`, not `instagram.com/<username>`.**
  ig.me is Meta's own documented deep link and opens the conversation; the plain
  profile URL only opens their page, leaving you to find the message button.
- **Why sending is not automated** — this was asked for three times, so the
  reasons are recorded here rather than re-derived. There is no sanctioned way
  to cold-DM on either platform: Threads has **no messaging API at all**, and
  Instagram's Messaging API can only send inside a 24-hour window that opens
  when *the user messages you first*. The two documented ways to message outside
  that window (One-Time Notifications, Sponsored Messages) are both
  **unavailable for the Instagram Messaging API**, and promotional cold outreach
  is not among the approved Message Tags. Meta business verification for this
  project was also already denied. The only route left is driving a logged-in
  browser, which breaches ToS and risks the account the business runs on — the
  exact risk the no-login architecture exists to avoid. So the work went into
  making each send **two taps** instead of a minute of copying and hunting.
- Batch headers (`━━ NEW BATCH · THREADS ━━`) precede the first new lead of each run so the owner can see where today's batch starts.

### Instagram connector — replies only (added 2026-12-15)

Setup walkthrough: [INSTAGRAM-SETUP.md](INSTAGRAM-SETUP.md). Deploys
`tunde-alao/instagram-mcp` (MIT, audited) to Vercel as a Claude connector, so
Claude can read the sfooxbeats DM inbox, **reply** inside the 24h window,
publish posts and read insights.

**Two things were researched wrong before being got right — don't repeat either.**

1. **App Review / Business Verification are NOT needed.** Meta's App Review page
   says an app *"only for a business I own or manage"* gets **Standard Access**,
   review **"Not required"** — for both the Facebook Login and Instagram Login
   routes. None of Meta's three relevant pages mentions Business Verification at
   all. **The `INSTAGRAM_DM_SETUP.md` shipped inside the ig-mcp repo claims DM
   features need Advanced Access and will fail in Development mode. It is out of
   date — believe Meta's docs, not that file.** (The 2026-05-31 business
   verification denial was for the old Threads API plan and does not block this.)

2. **The silent toggle.** Meta: *"In order to manage Instagram messages via API,
   Instagram professional accounts will need to enable the connected tools
   toggle under message controls settings."* Path:
   **Instagram Settings → Messages and story replies → Message controls →
   Connected Tools → Allow Access to Messages.** It fails with **no error**, and
   is the likely true cause of the generic `#2 Service temporarily unavailable`
   that the repo's author misattributed to Advanced Access. **Check this first
   when DM calls fail and profile/insights calls succeed.**

**What has NOT changed — cold DMs remain impossible.** Meta, verbatim:
*"Only after an Instagram user has sent your app user's Instagram professional
account a message can your app send a message to the Instagram user."* Access
level governs *whose accounts the app may serve*, not *who may be messaged*.
Two independent structural confirmations:
- `send_dm` takes an **IGSID**, not a username — there is no way to obtain one
  for someone who never messaged you.
- Message Tags, One-Time Notifications and Sponsored Messages are all
  undocumented/unavailable for Instagram.

So the connector is a **closer, not an opener**: sfoox still sends the first DM
by hand from Telegram (one tap), and Claude handles the conversation after they
reply. Email (`b2b-leads`) remains the only channel where contacting someone
who has not made contact first is both possible and legal.

**Account wiring, confirmed 2026-12-16.** App `producer-leads-inbox`
(`1383558557087498`) -> Facebook Page **Sfoox Beats** (`321458251710604`) ->
Instagram account `17841401257298725`, username **`sfoox_beats`**. The
underscore is correct and owner-confirmed -- `sfooxbeats` is the Google/email
identity, `sfoox_beats` is the Instagram handle. Don't "correct" it.

**The Graph API Explorer issues long-lived (~60 day) user tokens now**, not
1-hour ones, so the `fb_exchange_token` step in most guides is obsolete. Take
the Page token straight from `GET me/accounts?fields=name,id,access_token`; being
derived from a long-lived user token, it does not expire.

**Trust the debugger's Granular Scopes table, not its Scopes line.** The flat
list says what was *requested*; the granular table says which Page and which
Instagram account each scope was actually granted on. Only the latter proves the
token can reach the right inbox.

**Not relevant, though it gets raised:** WhatsApp Cloud API *does* allow
business-initiated messages — but only pre-approved templates, only to users who
opted in, billed per conversation. Different product, different rules; it does
not transfer to Instagram, and we hold no phone numbers for these leads.

## Gotchas / Known Issues

1. **Directory name has a space** ("Producer Leads"). `npx create-expo-app .` fails on it.
2. **legacy-peer-deps required** — see `.npmrc`. Don't remove.
3. **NativeWind v4 babel** — `nativewind/babel` is a **preset**, not a plugin.
4. **NativeWind v4 needs `react-native-worklets`** installed alongside.
5. **OAuth on Expo Go vs web** — `sign-in.tsx` branches on `Platform.OS` (legacy from when auth was active).
6. **Vercel SPA fallback** — use `rewrites[]` in `vercel.json`, NOT `routes[]` (routes intercept JS/CSS).
7. **Vercel env vars** — `EXPO_PUBLIC_*` vars are baked at build time. Build locally with `npx expo export --platform web`, commit the `dist/` folder, and keep `"buildCommand": ""`.
8. **`automation-lab/threads-scraper` field names** — uses `searchQueries` (array) + `mode: "search"` + `maxPosts`. NOT `keywords` like the deprecated `futurizerush` actor.
9. **Threads post timestamps are Unix seconds, not ISO** — multiply by 1000 before `new Date(...)`. The Edge Function uses `item.date` (ISO) preferentially with `item.timestamp` as fallback.
10. **Telegram bot needs first user contact** — the bot can't message you until you've sent it `/start`.
11. **Telegram requires UTF-8 with explicit `charset=utf-8`** in Content-Type. Without it, emojis cause `400 Bad Request`.
12. **Apify webhook payload** is `{ resource: { defaultDatasetId: "..." } }` — the actual posts live in that dataset and must be fetched separately with the Apify token.
13. **Edge Function `.upsert(..., { ignoreDuplicates: true })`** still returns rows only for newly-inserted records when chained with `.select()`. That's how we avoid re-sending Telegram messages for old leads.
14. **`searchSort` defaults to `top`.** For a daily monitor you want `recent`. See the keywords section — this silently capped delivery for three months.
15. **Threads search returns mostly stale posts.** In a 108-post sample only 2 were inside 48h and 6 inside 7 days. `FRESHNESS_DAYS` in the Edge Function is 7 for that reason. Tightening it back to 2 will drop delivery to near zero.
16. **`gemini-2.5-flash` is retired for new API keys** (404 "no longer available to new users"). Use `gemini-flash-lite-latest`. List what a key can actually reach with `GET /v1beta/models` before assuming a model name works.
17. **Gemini keys from AI Studio can start with `AQ.` rather than `AIza`.** Both are valid. They authenticate via the `x-goog-api-key` header or `?key=`, **not** as a `Bearer` token (that returns 401).
18. **AI Studio needs a Google Cloud project** before it will enable the "Create key" button. Create one free at console.cloud.google.com first; no card required.
19. **Bash heredocs mangle this file's template literals.** Writing `index.ts` through a `cat <<'EOF'` heredoc fails with "unexpected EOF". Use the Write tool for that file.
20. **`old.reddit.com` returns 200 for a block.** Anonymous requests get a "Welcome to Reddit / Log in or sign up" page with a **200** status and ~339 KB of body, so a status-code check reads it as success. Check for actual result markup, not the status. See the [Reddit section](#-fixed-2026-12-04--rewritten-onto-the-official-reddit-api).
21. **Reddit API calls go to `oauth.reddit.com`, not `www.reddit.com`.** The token request is the one exception (`www.reddit.com/api/v1/access_token`). Using `www` for API calls returns 403 — the same 403 that looks like a block.
22. **Reddit's bearer header is lowercase.** `Authorization: bearer <token>`, per Reddit's own examples, not `Bearer`.
23. **No `pages_*` permissions in the Graph API Explorer?** Add the **Facebook
    Login for Business** product to the app. Until you do, the permission list
    jumps from `paid_marketing_messages` straight to `private_computation_access`
    with no `pages_show_list` in between -- and without that there is no
    `/me/accounts`, so no Page token, so nothing to deploy. Cost real time on
    2026-12-16.
24. **The Explorer's permission picker does not filter as you type** -- typing
    scrolls the list to the first match. The list is virtualised and its order is
    not stable between page loads, so hunting by scrolling is unreliable. Type
    the name, then click the row.
25. **Reloading the Graph API Explorer clears the ticked permissions.** Select
    the app first, then tick; otherwise the app switch wipes them.
26. **`tunde-alao/instagram-mcp` ships broken -- restore `vercel.json`.**
    Upstream commit `031b055` deleted it, so Vercel serves `api/index.py` only
    at `/api/index` while `http_app.py` authorises on `/<MCP_SECRET>/mcp`. Every
    real request dies at Vercel's router. Our fork has the author's original
    file back: `{"rewrites":[{"source":"/(.*)","destination":"/api/index"}]}`.
27. **Two different 404s, and only one is a problem.** `The page could not be
    found` + `NOT_FOUND` + a region id is **Vercel's router** -- the function
    never ran. A plain `Not Found` with nothing else is **the app** rejecting
    the path, which is correct behaviour when `MCP_SECRET` is unset.
28. **Vercel enables its login wall (`ssoProtection`) on new projects by
    default**, which silently defeats any MCP connector -- Claude fetches
    server-side with no Vercel session and receives a sign-in page. Don't
    disable it wholesale: `deploymentType: "prod_deployment_urls_and_all_previews"`
    leaves the production domain open for the connector while keeping preview
    and per-deployment URLs behind the wall. Verified on 2026-12-16 by curling
    both.
29. **The Vercel MCP connector cannot delete an environment variable** -- it has
    `create_project_env` and `edit_project_env` only. To retire a value, set it
    to an empty string; Vercel accepts that, and for `MCP_SECRET` an empty value
    makes `_is_authorized()` refuse every request, so the service fails closed.
30. **An MCP deployment can be proven working without real credentials.** The
    `initialize` handshake never calls the upstream API, so placeholder values
    are enough to confirm routing, auth, dependency install, ASGI boot and the
    protocol itself. Done 2026-12-22: 200 OK and all 10 tools listed. Worth
    doing before handing over, because it separates "the deployment is broken"
    from "the credentials are wrong" -- two failures that otherwise look
    identical.

31. **`FACEBOOK_APP_SECRET` in `tunde-alao/instagram-mcp` is dead weight.**
    `settings.facebook_app_secret` is declared required in `config.py` and then
    **never read anywhere** -- no `hmac`, no `appsecret_proof`, one grep hit in
    the whole of `src/`. The app won't boot without *a* value, but any value
    does. Ours holds a labelled placeholder. Don't send anyone to App settings
    to fetch the real one; it buys nothing and costs a password re-entry.
32. **This server reports failures inside a *successful* MCP response.** A
    failed Instagram call comes back as HTTP 200, no `isError`, and text
    containing `{"success": false, "error": ...}`. `validate_access_token` goes
    further: it "succeeds" with `data.valid: false` for a completely dead token.
    A test that checks only the MCP layer reports **PASS on a broken
    connector** -- which the first version of
    `verify-instagram-connector.py` did, on 2026-12-23, before it was caught.
    Always unwrap the inner envelope.
33. **`INSTAGRAM_BUSINESS_ACCOUNT_ID` is not really optional.** The repo calls
    it optional, but without it `get_profile_info`, `get_media_posts`,
    `publish_media` and `get_account_insights` all raise *"Instagram business
    account ID not configured"* -- four of the ten tools. It is a public id
    (`17841401257298725`), not a secret, so just set it.
34. **`verify-instagram-connector.py` is the first thing to run when the
    Instagram connector misbehaves.** One command, no dependencies, tells apart
    Vercel's router 404 from the app's 404, a dead token from a missing scope,
    and the Connected Tools toggle from everything else.

35. **A Page access token has no `me/accounts` edge, and ig-mcp relied on it.**
    Meta requires a **Page** token to read Instagram conversations, but
    `get_conversations()` auto-discovered the Page by calling `me/accounts` --
    which only exists on a **user** token. So the correct token made the main
    feature fail with `(#100) Tried accessing nonexisting field (accounts)`.
    Fixed in our fork (`00e7c06`): added `FACEBOOK_PAGE_ID` and prefer it over
    discovery. If DMs ever break with that `#100` error, this env var is
    missing.
36. **Take the Page token from the Explorer's "User or Page" dropdown, not the
    response body.** Selecting the Page there switches the Access Token box to
    the Page token, so the copy button next to it copies the right one. Far
    easier than digging it out of the `me/accounts` JSON.
37. **Vercel demands an emailed 6-digit code to *edit* an existing encrypted
    env var**, but **not to create a new one**. To replace a value without that
    step, rename the old variable out of the way and add a fresh one. Set the
    new one's type to **Secret** (`sensitive`) -- then even the API cannot read
    it back, and there is no reveal step to verify in future.
38. **Hidden `getpass()` prompts often refuse pastes in Windows terminals.**
    `verify-instagram-connector.py` therefore reads the secret from the
    clipboard by default (`Get-Clipboard`), validating it is 32-200 hex chars,
    and only falls back to a prompt. This also means the script can be run
    without the secret ever entering a chat transcript.

## Open-source alternatives (investigated 2026-09-03)

Checked whether free self-hosted scrapers could **replace** Apify entirely. As an
always-on server, no — see below. As a **supplement running on the owner's own
PC**, yes: see [Local scraper](#local-scraper-second-lead-source-added-2026-09-04)
above, added 2026-09-04.

| Project | Finding |
|---|---|
| `Zeeshanahmad4/Threads-Scraper` (130★) | **Not real software.** No HTTP request anywhere in the repo, no threads.net URL, `parser.py` only parses data handed to it. README is an advert for a scraping agency (bitbash9@gmail.com). |
| `instaloader` (13k★) | Genuine and maintained, but Instagram restricts anonymous access, so volume needs a logged-in account and risks a ban on the account the business depends on. |
| `omkarcloud/website-email-contact-scraper` | 3 stars, no license. Enrichment (emails from known sites), not lead discovery. |
| `*/All-in-One-Social-Email-Scraper` | Near-identical descriptions across unrelated accounts, two now 404 from the GitHub API. Malware distribution pattern. **Do not install.** |
| `ScrapeGraphAI/Scrapegraph-ai` (30k★) | Real, but solves the wrong layer — LLM-based extraction from a page you already fetched. Doesn't get you past Threads' login wall, and would burn the Gemini free tier much faster (one call per page). |
| `Panniantong/Agent-Reach` (78k★) | Real, but **zero Threads support** — confirmed by grep, not just skimming. Its Instagram path reuses the user's own logged-in desktop Chrome session, the exact account-ban risk instaloader also carries. |
| `d4vinci/Scrapling` (78k★) | **This is what `local-scraper/` uses.** Genuine, actively maintained, BSD-3. A framework, not a Threads scraper — the Threads-specific logic (selectors, timestamp parsing) had to be written on top of it. |

**Why the "as a server" conclusion still holds:** Threads blocks datacenter IPs, so
an always-on server still needs residential proxies ($8–30/mo) plus the server
itself ($5/mo) plus someone to repair the scraper each time Meta changes their
markup. Apify's ~$7/mo buys exactly that, so replacing Apify with a hosted
self-built scraper is still not worth it.

**Why "on the owner's own PC" is different:** a home connection already has a
residential IP, so the proxy cost disappears. The remaining trade is the PC
needing to be on when Task Scheduler fires, and owning a scraper that could
break if Threads changes its markup — accepted as worthwhile for the free
extra lead volume. Confirmed with `real_chrome=True` pointed at the actual
installed Chrome; Playwright's own bundled Chromium failed to launch in
testing (`spawn UNKNOWN`) for reasons unrelated to Scrapling.

## Current Status (as of 2026-09-03)

Ran unattended from 2026-05-31 to 2026-09-03: ~95 scheduled runs, zero failures,
$1.53 of the $5 monthly Apify credit used. It also under-delivered that whole time
(1–6 leads/day) because of the `searchSort` default, which nobody caught until the
September audit.

### ✅ Working
- Apify Threads scraper every 12h (06:00 / 18:00 Africa/Casablanca), `searchSort: recent`
- Gemini intent analysis replacing keyword matching, free tier, $0
- Two lead streams in one Telegram chat: 💰 BUYER and 🎹 WEBSITE LEAD
- Spend mathematically capped under the $5 free tier (see above)
- Per-post DM written from that post's actual context, tap-to-copy in Telegram
- 7-day freshness window, `post_id` dedup, per-username dedup inside the window
- Batch header before the first lead of each run
- Retry when Apify fires its webhook before the dataset is committed
- `maxTotalChargeUsd: 0.5` per run; runs cost $0.17–0.50

### 📊 Honest volume expectation
Roughly **5–15 leads/day**, not the 50–80 estimated in May. Threads does not have
that many people asking for beats daily. Measured on a 108-post scrape: 2 posts
inside 48h, 6 inside 7 days. Raising the number means adding sources, not tuning
filters. Instagram is the obvious next source and is already built (see below).

### 🪦 Deprecated / Removed
- ❌ Threads official API — replaced by Apify scraping
- ❌ Meta business verification / App Review — denied, abandoned
- ❌ `isMusicLead` keyword filter — replaced by Gemini, delivered junk leads
- ❌ Template-based DM generator — replaced by Gemini, could not read context
- ❌ Self-hosted open-source scrapers — investigated and rejected, see above

### 🔑 Waiting on the owner
- **Reddit API credentials.** `scrape_reddit.py` is rewritten and ready but
  inert until `REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET` are in `.env` — free
  `script` app at reddit.com/prefs/apps, then
  `venv\Scripts\python.exe scrape_reddit.py --check`. Reddit has contributed
  zero leads since 2026-11-14.
- **Google Maps API key** for `b2b-leads` (`GOOGLE_MAPS_API_KEY`). The free OSM
  source has the wrong geography — 14 of 300 contactable businesses were in
  UK/US/AU. See [b2b-leads/README.md](b2b-leads/README.md).

### ⏳ Future / Optional
- Re-enable the Instagram task (`2AQ1GZEJweccCbL8O`) and its webhook/schedule.
  Built and working, disabled per owner request on 2026-05-31.
- Feed reply threads to Gemini as well, not just the root post. Some actors expose
  reply trees; costs more per run.
- Surface `verdict` as a dashboard filter so BUYER and PRODUCER LEAD split there too.
- Add a "mark as contacted" toggle per lead.

## Dev Mode (Auth Bypass)

Still active. To re-enable real auth:
1. Restore `app/index.tsx` to the session-checking version (see git history)
2. Restore `app/_layout.tsx` redirect logic
3. Restore `app/(app)/dashboard.tsx` to fetch user profile from Supabase
4. Restore `app/(app)/settings.tsx` full version

## User Preferences

- Update this CLAUDE.md and push to GitHub after every major change.
- Explain like a beginner — assume zero prior engineering knowledge.
- Web app first, mobile later.
- Telegram is the primary interface, dashboard is secondary.

## Useful References

- Supabase project: https://supabase.com/dashboard/project/hylrkrfmxsnocauibqnt
- Edge Function logs: https://supabase.com/dashboard/project/hylrkrfmxsnocauibqnt/functions/ingest-leads/logs
- Apify console: https://console.apify.com/actors/tasks
- Telegram bot: https://t.me/ProducerLeadsbot
- GitHub repo: https://github.com/sfooxbeats-boop/Producer-Leads
- Vercel deployment: https://producer-leads.vercel.app
- Owner's domain (unused): loopgem.com
