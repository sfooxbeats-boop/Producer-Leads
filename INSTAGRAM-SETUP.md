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

## Step 2 — Facebook developer app

1. Go to **developers.facebook.com** → sign up as a developer (free).
2. **My Apps → Create App**.
   - Use case: **Other**
   - App type: **Business**
3. In the app, add the **Instagram** product.
4. **App settings → Basic** — copy these two and keep them somewhere safe:
   - **App ID** → this is `FACEBOOK_APP_ID`
   - **App Secret** (click Show) → this is `FACEBOOK_APP_SECRET`

Leave the app in **Development mode**. That is correct and sufficient here.

---

## Step 3 — Access token

Three sub-steps: a short-lived token, then a long-lived one, then the Page token.
The Page token is the one you actually deploy.

### 3a. Short-lived user token

1. Go to **developers.facebook.com/tools/explorer** (Graph API Explorer).
2. Top right: select **your app**.
3. Click **Generate Access Token** and grant these permissions:

   ```
   pages_show_list
   pages_read_engagement
   business_management
   instagram_basic
   instagram_manage_insights
   instagram_content_publish
   instagram_manage_comments
   instagram_manage_messages
   ```

4. Copy the token it gives you. It expires in about an hour — that's fine, it's
   only a stepping stone.

### 3b. Exchange it for a long-lived token (60 days)

Paste your three values into this, then run it:

```powershell
$appId="PASTE_APP_ID"; $appSecret="PASTE_APP_SECRET"; $short="PASTE_SHORT_TOKEN"; (Invoke-RestMethod "https://graph.facebook.com/v22.0/oauth/access_token?grant_type=fb_exchange_token&client_id=$appId&client_secret=$appSecret&fb_exchange_token=$short").access_token
```

### 3c. Get the Page token — this is the one you deploy

Paste the long-lived token from 3b:

```powershell
$long="PASTE_LONG_TOKEN"; (Invoke-RestMethod "https://graph.facebook.com/v22.0/me/accounts?access_token=$long").data | Select-Object name, id, access_token | Format-List
```

That prints your Page(s). The `access_token` of the Page your Instagram is
linked to is your **`INSTAGRAM_ACCESS_TOKEN`**.

**Why this one:** Page tokens derived from a long-lived user token don't expire,
so you won't be re-doing this every 60 days. Instagram DMs are delivered through
the linked Page, which is why it's a Page token and not a user token.

---

## Step 4 — Your own secret

This protects your Instagram. Anyone holding your full URL can control your
account, so generate your own — don't reuse one from a chat window:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

That value is `MCP_SECRET`.

---

## Step 5 — Put the code on your GitHub

1. Go to **github.com/tunde-alao/instagram-mcp**
2. Click **Fork** (top right) → **Create fork**.

That's it — it's now at `github.com/sfooxbeats-boop/instagram-mcp`.

**The code was audited before you deploy it** (2026-12-15): MIT licensed, the
only host it ever contacts is `graph.facebook.com`, no `eval`/`exec`/
`subprocess`/obfuscation anywhere, and the secret-URL check uses
`hmac.compare_digest` (constant-time) and refuses every request if `MCP_SECRET`
is unset. It is safe to deploy. Don't change the code.

---

## Step 6 — Deploy on Vercel

1. Go to **vercel.com/new**
2. Import your fork `sfooxbeats-boop/instagram-mcp`
3. **Set Root Directory to `ig-mcp`** — expand "Root Directory" and pick it.
   Deploy fails without this.
4. Add these four **Environment Variables**:

   | Name | Value |
   |---|---|
   | `INSTAGRAM_ACCESS_TOKEN` | the Page token from 3c |
   | `FACEBOOK_APP_ID` | from step 2 |
   | `FACEBOOK_APP_SECRET` | from step 2 |
   | `MCP_SECRET` | from step 4 |

   (`INSTAGRAM_BUSINESS_ACCOUNT_ID` is optional — skip it.)

5. **Deploy.**

Your connector URL is:

```
https://<your-project>.vercel.app/<MCP_SECRET>/mcp
```

Treat that whole URL like a password.

---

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
