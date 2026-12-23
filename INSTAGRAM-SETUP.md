# Instagram connector — setup guide

Connects Claude to the **sfooxbeats** Instagram account so it can read your DMs,
reply to them, publish posts, and read your insights.

**What this is for:** handling the *conversation after* a lead replies to you.
You still send the first DM yourself from Telegram (one tap). Once they reply,
Claude can take over.

**What it cannot do:** send the first message. Meta's documentation is explicit —
*"Only after an Instagram user has sent your app user's Instagram professional
account a message can your app send a message to the Instagram user."* No
setting, permission or access level changes this. Don't go looking for one.

---

## Before you start

You already have: a GitHub account (`sfooxbeats-boop`) and a Vercel account.

You need to get: an Instagram **professional** account linked to a **Facebook
Page**, and a Meta developer account. Steps 1 and 2 cover both.

**No App Review. No Business Verification.** Meta's App Review page says an app
*"only for a business I own or manage"* gets **Standard Access**, review **not
required**. (The `INSTAGRAM_DM_SETUP.md` inside the ig-mcp repo claims otherwise
— it is out of date. Ignore it.)

---

## Step 1 — Instagram account, and THE TOGGLE

This is the step people miss, and it fails **silently** — no error anywhere.
A missing toggle is the most likely cause of a vague "#2 Service temporarily
unavailable" later.

1. In the Instagram app → **Settings → Account type and tools** → switch to a
   **Professional account** (Business or Creator) if it isn't already.
2. Link it to a **Facebook Page**. Instagram app →
   **Settings → Account type and tools → Share to other apps** (or
   **Linked accounts**) → connect your Facebook Page. Create a free Page first
   if you don't have one.
3. **Turn the toggle on.** Meta's exact menu path:

   > **Instagram Settings → Messages and story replies → Message controls →
   > Connected Tools → toggle "Allow Access to Messages"**

   The wording moves around a little between app versions — look for
   *Connected Tools* under message controls.

Do not skip 3. Nothing about DMs works without it.

---

## Step 2 — Facebook developer app ✅ DONE 2026-12-15

The app already exists — skip to Step 3.

| | |
|---|---|
| App name | **producer-leads-inbox** |
| **App ID** (`FACEBOOK_APP_ID`) | **1383558557087498** |
| App type | Business · **Development mode** · no business portfolio |
| Instagram product | added, configured via **API setup with Facebook login** |

Three things learned doing it, so they don't cost time again:

- **Meta rejects "ig" in app names** as a trademark term (also FB, Face, Book,
  Insta, Gram, Rift). That's why it's `producer-leads-inbox`.
- **Instagram → "API setup with Facebook login"**, NOT "Unified login". Meta
  flags Facebook login as *legacy*, but it is the one this repo needs — it uses
  a Page token against `graph.facebook.com`. Unified/Instagram login issues a
  different token for `graph.instagram.com` and will silently not work here.
- **The old "Producer Leads" app (ID 1844958776415693) is not reusable** — it is
  locked to the Threads API use case and still shows the unfinished Business
  verification / App Review checklist from the May denial. Leave it alone.

Still needed from this app: the **App Secret**, at
**App settings → Basic → App Secret → Show**.

<details>
<summary>Original instructions (for reference)</summary>

### Step 2 — Facebook developer app

1. Go to **developers.facebook.com** → sign up as a developer (free).
2. **My Apps → Create App**.
   - Use case: **Other**
   - App type: **Business**
3. In the app, add the **Instagram** product.
4. **App settings → Basic** — copy these two and keep them somewhere safe:
   - **App ID** → this is `FACEBOOK_APP_ID`
   - **App Secret** (click Show) → this is `FACEBOOK_APP_SECRET`

Leave the app in **Development mode**. That is correct and sufficient here.

</details>

---

## Step 3 -- Access token  (done 2026-12-16)

Done in the browser. What the account actually looks like:

| | |
|---|---|
| Facebook Page | **Sfoox Beats** -- id `321458251710604` |
| Instagram account | id `17841401257298725`, username **`sfoox_beats`** |
| `FACEBOOK_APP_ID` | `1383558557087498` |
| `INSTAGRAM_BUSINESS_ACCOUNT_ID` | `17841401257298725` (optional in the repo) |

All eight permissions were granted and the token debugger's **Granular Scopes**
table confirms they bound to the right objects -- `pages_show_list` and
`pages_read_engagement` to the Page, the five `instagram_*` ones to the
Instagram account. That table is the real proof; the flat "Scopes" line above it
only says a scope was requested, not what it was granted *on*.

**The 1-hour-token advice is out of date.** The Graph API Explorer now issues a
**long-lived user token (~60 days) directly** -- the debugger read
`Expires: in about 2 months` on a token 38 seconds old. So there is no
`fb_exchange_token` step and no Access Token Tool "Extend" button to hunt for
(that button no longer exists on that page either). Go straight from the
Explorer's token to the Page token.

**Getting the Page token** -- in the Explorer, run:

```
GET me/accounts?fields=name,id,access_token
```

The `access_token` in that response is the Page access token and is what
`INSTAGRAM_ACCESS_TOKEN` must be set to. Because it is derived from a long-lived
user token it does **not** expire. A Page token derived from a *short-lived*
user token expires with it -- that is the mistake to avoid.

### The two secrets, and where to get them

Neither is written down here, because this file is in a public repo.

- **`INSTAGRAM_ACCESS_TOKEN`** -- the Page token from the call above. Copy it
  from the Explorer's response pane.
- **`FACEBOOK_APP_SECRET`** -- App settings -> Basic -> App Secret -> Show
  (needs your Facebook password). It is also the half after the `|` in the App
  Token shown at developers.facebook.com/tools/accesstoken, which does not need
  a password.

Paste both straight into Vercel's environment variables. Do not paste them into
a chat window, and do not commit them.

### The Instagram handle is `sfoox_beats`, with an underscore

Confirmed by the owner 2026-12-16. It is the correct and only account -- not a
typo for `sfooxbeats`, which is the Google/email identity used elsewhere in this
project. Don't "fix" it.

### Not yet verified

Whether a DM call actually succeeds. The highest-value check is:

```
GET me/conversations?platform=instagram
```

run in the Explorer with the **Page token** selected in the *User or Page*
dropdown. If that returns a list (even an empty one) the
[Connected Tools toggle](#step-1--turn-on-the-instagram-toggle) is correctly on
and messaging works. If it returns **`#2 Service temporarily unavailable`**,
that toggle is the first thing to re-check -- not App Review.

## Step 4 — Your own secret

This protects your Instagram. Anyone holding your full URL can control your
account, so generate your own — don't reuse one from a chat window:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

That value is `MCP_SECRET`.

---

## Step 5 -- Put the code on your GitHub

1. Sign in at **github.com** (account: `sfooxbeats-boop`).
2. Go to **github.com/tunde-alao/instagram-mcp**
3. Click **Fork** (top right) -> **Create fork**.

It is then at `github.com/sfooxbeats-boop/instagram-mcp`.

**The code was audited before you deploy it** (2026-12-15): MIT licensed, the
only host it ever contacts is `graph.facebook.com`, no `eval`/`exec`/
`subprocess`/obfuscation anywhere, and the secret-URL check uses
`hmac.compare_digest` (constant-time) and refuses every request if `MCP_SECRET`
is unset. It is safe to deploy. Don't change the code.

**Why fork rather than upload the files directly?** Vercel can deploy from
uploaded files with no Git repo at all, and the Vercel connector in Claude is
authenticated and can do it. It was deliberately not used: that route means
re-transmitting ~78 KB of Python (35 KB of `instagram_mcp_server.py` alone)
rather than copying exact bytes, and a silent transcription error in audited
security code is a worse outcome than one sign-in. Forking deploys the exact
reviewed commit. If a future situation really needs the no-Git route, upload
from a local clone and then diff the deployed files back against it.

## Step 6 -- Deploy on Vercel  (project created 2026-12-16)

Already done via the Vercel connector -- no need to use vercel.com/new:

| | |
|---|---|
| Project | **instagram-mcp** -- `prj_3Z5FA5HAnL9DUHdfxuGEtA7qbtbv` |
| Team | `team_U9SxQHM4CLGnkqzmSnMHXbOl` (Sfoox Beats) |
| Git source | `sfooxbeats-boop/instagram-mcp`, branch `main` |
| **Root Directory** | **`ig-mcp`** -- set at creation. The build fails without it. |
| Production host | **`instagram-mcp-swart.vercel.app`** (also `instagram-mcp-sfoox-beats-projects.vercel.app`) |
| First build | commit `f995ab2`, READY in 12s, 2026-12-16 |
| `FACEBOOK_APP_ID` | already set (not a secret) |

### Vercel Authentication must be turned OFF

`create_project` returned `ssoProtection: { enabled: true }` -- Vercel turns its
login wall on by default for this team. **That silently breaks the connector**:
Claude fetches the URL from its own servers with no Vercel session, so it would
receive a sign-in page rather than the MCP endpoint, and the failure looks like
a broken connector rather than a protection setting.

Turn it off at **Project -> Settings -> Deployment Protection -> Vercel
Authentication -> Disabled**.

What that trades: the deployment becomes reachable by anyone who knows the URL.
That is the design -- `MCP_SECRET` is embedded *in the path*, checked with
`hmac.compare_digest`, and every request without it gets a 404. The secret URL
is the authentication. Which is also why the URL is a password: anyone holding
it controls the Instagram account.

### The upstream repo ships broken -- `vercel.json` had been deleted

Found and fixed 2026-12-16. Upstream commit `031b055` ("Delete vercel.json")
removed the only routing config, and **every deployment of that repo is broken
as a result**, including the author's own documented URL shape.

Why it matters: with no `vercel.json`, Vercel serves `api/index.py` only at
`/api/index`. But `http_app.py` authorises on the *exact* path
`/<MCP_SECRET>/mcp`, so a real request hits Vercel's router first and comes back
as Vercel's `NOT_FOUND` page -- the Python function never runs.

The fork now carries the author's original file again, recovered from
`031b055^`, at `ig-mcp/vercel.json`:

```json
{
  "$schema": "https://openapi.vercel.sh/vercel.json",
  "rewrites": [{ "source": "/(.*)", "destination": "/api/index" }]
}
```

**How to tell the two 404s apart** -- this is the whole diagnosis in one line:

| What you get | Meaning |
|---|---|
| `The page could not be found` + `NOT_FOUND` + a region id | **Vercel's router.** The function never ran -- routing is broken. |
| plain `Not Found`, nothing else | **The app.** It ran and rejected the path. Routing is fine. |

After the fix every path returns the plain `Not Found`, because `MCP_SECRET` is
unset and `_is_authorized()` refuses everything -- the service fails closed, so
it was never exposed while unconfigured.


### The three remaining environment variables

Project -> Settings -> Environment Variables:

| Name | Value |
|---|---|
| `INSTAGRAM_ACCESS_TOKEN` | the Page token from step 3 |
| `FACEBOOK_APP_SECRET` | App settings -> Basic -> Show |
| `MCP_SECRET` | from step 4 |

Mark the token and the app secret **Sensitive** when adding them. Vercel then
refuses to display them again in the dashboard or the API; the running function
can still read them. There is no reason for them to ever be readable back.

Then **Redeploy** -- environment variables are only read at request time here,
but a redeploy is the reliable way to be sure they are picked up.

Your connector URL is:

```
https://instagram-mcp-swart.vercel.app/<MCP_SECRET>/mcp
```

Treat that whole URL like a password.

### The deployment is proven working -- only the values are missing

Verified end-to-end on 2026-12-22, **without using any real credential**. The
three variables were set to throwaway placeholders, a deployment was made, and
the MCP endpoint was called directly:

```bash
curl -s -X POST "https://instagram-mcp-swart.vercel.app/<MCP_SECRET>/mcp" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  --data '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"probe","version":"1"}}}'
```

It answered **HTTP 200** with a valid JSON-RPC result naming
`instagram-mcp-server` v1.0.0, and `tools/list` returned **all 10 tools**:
`get_profile_info`, `get_media_posts`, `get_media_insights`, `publish_media`,
`get_account_pages`, `get_account_insights`, `validate_access_token`,
`get_conversations`, `get_conversation_messages`, `send_dm`.

**Why this is worth having done.** It separates two failures that otherwise look
identical. The routing, the secret check, the Python dependency install, the
ASGI boot and the MCP protocol handshake are now all known-good. So if anything
goes wrong after the real values go in, the cause is the values -- the token,
the app secret, or the Connected Tools toggle -- and not the deployment. The
placeholders were blanked again immediately afterwards and the test URL
re-checked: it returns 404.

The MCP handshake never touches Instagram, which is what makes this test
possible with fake credentials. Note that `config.py` marks
`instagram_access_token`, `facebook_app_id` and `facebook_app_secret` as
**required**, so the app will not boot at all with any of them absent -- that is
why placeholders were needed rather than simply setting `MCP_SECRET` alone.

### Only TWO values are still missing, and both already exist -- edit, don't create

Reduced from three to two on 2026-12-23 after reading the source properly.

**`FACEBOOK_APP_SECRET` is already filled in with a placeholder, on purpose.**
`settings.facebook_app_secret` is **never read anywhere in the codebase** -- a
grep over the whole of `src/` finds exactly one reference to it, the line in
`config.py` that declares it. There is no `hmac`, no `sha256`, no
`appsecret_proof`. It is a required pydantic field and nothing else, so the app
refuses to boot without *some* value but never looks at it. It now holds
`unused-by-this-app-see-CLAUDE-md-gotcha-31`. **Do not go and fetch the real
one** -- that step cost a trip into App settings and a password re-entry for no
functional gain.

**`INSTAGRAM_BUSINESS_ACCOUNT_ID` is now set** to `17841401257298725`. It is a
public id, not a secret. It is not optional in practice: without it
`get_profile_info`, `get_media_posts`, `publish_media` and
`get_account_insights` all fail with *"Instagram business account ID not
configured"* -- four of the ten tools.

So, in **Project -> Settings -> Environment Variables**, edit these two:

| Name | Value | Where it comes from |
|---|---|---|
| `INSTAGRAM_ACCESS_TOKEN` | the **Page** token from step 3 | Graph API Explorer, `GET me/accounts?fields=name,id,access_token` |
| `MCP_SECRET` | `python -c "import secrets; print(secrets.token_hex(32))"` | you generate it; never reuse one from a chat window |

Then **Redeploy**.

**Blanking is the only way to retire a value here** -- the Vercel MCP connector
exposes `create_project_env` and `edit_project_env` but **no delete**. Setting
the value to an empty string is accepted and is what makes the server fail
closed.

### Verify it with one command instead of guessing

`verify-instagram-connector.py` in the Producer Leads repo tests the whole
chain and names the specific cause of any failure:

```
python verify-instagram-connector.py <YOUR_MCP_SECRET>
```

It needs no installed packages, talks only to your own Vercel deployment, and
never writes the secret anywhere. It checks, in order: the MCP handshake, all
ten tool names, `validate_access_token`, `get_profile_info`, `get_media_posts`
and `get_conversations` -- and for each failure prints what happened and what to
do, including telling apart Vercel's router 404 from the app's own 404, and
recognising the Connected Tools toggle by its signature (steps 3 and 4 pass, 5
refuses).

**The trap it was built to avoid, found by running it:** this server answers a
*failed* Instagram call with a perfectly **successful** MCP response whose text
happens to contain `{"success": false, ...}`. It does **not** set `isError`. The
first version of the script checked only the MCP layer and cheerfully reported
`PASS` on a completely dead token. Any test you write against this server must
unwrap that inner envelope, and for `validate_access_token` must check
`data.valid` specifically -- that call "succeeds" even when the token is
garbage.

### ✅ LIVE AND VERIFIED WORKING -- 2026-12-23

All six checks pass against the production deployment:

| Check | Result |
|---|---|
| MCP handshake | `instagram-mcp-server v1.0.0` |
| Tools exposed | all 10 |
| `validate_access_token` | `valid=True` |
| `get_profile_info` | `sfoox_beats` / `17841401257298725` / "Sfoox \| Music Producer & Sound Designer" |
| `get_media_posts` | ok |
| `get_conversations` | **ok** |

`get_conversations` passing also proves the **Connected Tools toggle** from
step 1 is already on -- it was never actually confirmed before.

**Confirmed again from inside Claude itself**, through the installed custom
connector rather than the test script: `validate_access_token` valid,
`get_profile_info` returned @sfoox_beats (990 followers, 33 posts), and
`get_conversations` returned 10 real threads, the newest the same day. The
connector is in service.

**Known cosmetic limit:** `get_conversations` returns `participants` and
`message_count` as `null` -- the list call asks for fields Meta only populates
per-thread. Use `get_conversation_messages` with a conversation id to see who
and what. Not worth patching.

### Final environment variables

| Name | Value | Secret? |
|---|---|---|
| `INSTAGRAM_ACCESS_TOKEN` | Page token for Sfoox Beats | **yes** (`sensitive`) |
| `MCP_SECRET` | 64 hex chars, owner-generated | **yes** (`sensitive`) |
| `FACEBOOK_PAGE_ID` | `321458251710604` | no |
| `INSTAGRAM_BUSINESS_ACCOUNT_ID` | `17841401257298725` | no |
| `FACEBOOK_APP_ID` | `1383558557087498` | no |
| `FACEBOOK_APP_SECRET` | placeholder -- never read by the code | no |

Two dead variables remain, `UNUSED_OLD_EMPTY_SLOT` and
`UNUSED_OLD_MCP_SECRET_SLOT`, both empty. They are the renamed originals (see
below) and can be deleted in the Vercel UI at any time.

### Two upstream bugs had to be fixed to get here

1. **`vercel.json` deleted upstream** (`031b055`) -- restored, or every request
   dies at Vercel's router. See gotcha 26.
2. **`get_conversations` auto-discovered the Page via `me/accounts`**, which
   does not exist on a Page token. Meta *requires* a Page token for
   conversations, so the correct token broke the main feature with
   `(#100) Tried accessing nonexisting field (accounts)`. Fixed in our fork
   (`00e7c06`) by adding `FACEBOOK_PAGE_ID` and preferring it over discovery.

**Both were found by running the verifier, not by reading the code.**

### Getting the Page token, the easy way

Not from the `me/accounts` response body. In the Graph API Explorer, set the
**"User or Page"** dropdown to the Page (**Sfoox Beats**) -- the Access Token
box switches to the Page token and the copy icon beside it copies the right
one. Being derived from a long-lived user token, **it does not expire**.

### Vercel's reveal-verification trap

Editing an existing encrypted variable makes Vercel email a 6-digit code.
Creating a *new* variable does not. To replace a value without that step,
rename the old variable out of the way and add a fresh one with type
**Secret**. That also makes the value unreadable afterwards -- by anyone,
including the API -- so there is no reveal step next time either.

### Re-testing at any time

```
python verify-instagram-connector.py
```

With no argument it reads `MCP_SECRET` from the clipboard (hidden prompts
refuse pastes in many Windows terminals). It prints no secrets.

## Step 7 — Add it to Claude

**Settings → Connectors → Add custom connector.** Name it `Instagram`, paste the
URL, leave everything else empty, **Add**. Then switch it on in a chat from the
tools menu.

---

## Test it

Ask Claude, in order:

1. `Validate my Instagram access token` — proves steps 2–3 worked.
2. `What are my last 5 Instagram posts and how did they do?` — proves the
   non-DM half works.
3. `List my Instagram DM conversations` — proves the toggle in step 1 worked.
4. Send yourself a DM from another account, then:
   `Reply to the newest conversation with "got it, one sec"`

If 1 and 2 pass but 3 fails → it is almost certainly the **step 1 toggle**.
Go back and check it before suspecting anything else.

---

## Tools you get

| Tool | What it does |
|---|---|
| `get_conversations` | list DM threads |
| `get_conversation_messages` | read one thread |
| `send_dm` | **reply** (24h window; recipient must have messaged first) |
| `publish_media` | post an image or video |
| `get_media_posts` / `get_media_insights` | your posts and their numbers |
| `get_account_insights` / `analyze_engagement` | account performance |
| `hashtag_analysis` / `content_strategy` | what to post |
| `get_profile_info` / `get_account_pages` / `validate_access_token` | basics |

`send_dm` takes an **IGSID** (an internal per-conversation user ID), not a
username. That is the structural reason cold DMs are impossible: there is no way
to obtain an IGSID for someone who has never messaged you.

---

## Maintenance

- Page tokens from a long-lived user token don't expire, but Meta can still
  invalidate them (password change, permission change). If things stop working,
  re-run step 3 and update the variable in Vercel.
- `publish_media` and `send_dm` take real actions. Read the approval prompt.
- If the URL ever leaks: generate a new `MCP_SECRET`, update it in Vercel,
  redeploy, and update the connector URL in Claude.
