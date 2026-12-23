#!/usr/bin/env python3
"""Test the Instagram MCP connector end to end, and say exactly what is wrong.

    python verify-instagram-connector.py <YOUR_MCP_SECRET>

Nothing is sent anywhere except your own Vercel deployment. The secret is
never printed, never written to a file, and never leaves this machine.

Why this exists: when the connector "doesn't work" there are six quite
different causes that all look identical from inside Claude. This separates
them and names the one you actually have. See INSTAGRAM-SETUP.md.

Needs no installed packages -- standard library only.
"""

import getpass
import json
import sys
import urllib.error
import urllib.request

HOST = "https://instagram-mcp-swart.vercel.app"
TIMEOUT = 30

# Every tool the server should expose, from instagram_mcp_server.py.
EXPECTED_TOOLS = {
    "get_profile_info",
    "get_media_posts",
    "get_media_insights",
    "publish_media",
    "get_account_pages",
    "get_account_insights",
    "validate_access_token",
    "get_conversations",
    "get_conversation_messages",
    "send_dm",
}

GREEN, RED, YELLOW, DIM, RESET = (
    "\033[92m", "\033[91m", "\033[93m", "\033[2m", "\033[0m",
)

_passed = 0
_failed = 0


def ok(label, detail=""):
    global _passed
    _passed += 1
    print(f"  {GREEN}PASS{RESET}  {label}" + (f"  {DIM}{detail}{RESET}" if detail else ""))


def fail(label, why, fix):
    global _failed
    _failed += 1
    print(f"  {RED}FAIL{RESET}  {label}")
    print(f"        {RED}What happened:{RESET} {why}")
    print(f"        {YELLOW}What to do:{RESET}    {fix}")


def warn(label, why, fix):
    print(f"  {YELLOW}WARN{RESET}  {label}")
    print(f"        {why}")
    print(f"        {YELLOW}What to do:{RESET}    {fix}")


def rpc(url, method, params=None, req_id=1):
    """One JSON-RPC call. Returns (http_status, parsed_or_raw_text)."""
    payload = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = r.read().decode("utf-8", "replace")
            status = r.status
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        status = e.code
    except urllib.error.URLError as e:
        return 0, f"could not reach {HOST}: {e.reason}"

    # Streamable HTTP may answer as server-sent events even when asked for JSON.
    if body.lstrip().startswith("event:") or "\ndata: " in body:
        for line in body.splitlines():
            if line.startswith("data: "):
                body = line[6:]
                break
    try:
        return status, json.loads(body)
    except json.JSONDecodeError:
        return status, body


def diagnose_non_200(status, body):
    """Turn a non-200 into the specific cause. The two 404s mean opposite things."""
    text = body if isinstance(body, str) else json.dumps(body)
    low = text.lower()
    if status == 404 and "not_found" in low and "could not be found" in low:
        return (
            f"HTTP 404 from Vercel's router, not from the app.",
            "Routing is broken -- ig-mcp/vercel.json is missing from the repo. "
            "See gotcha 26 in CLAUDE.md.",
        )
    if status == 404:
        return (
            "HTTP 404 and the app's own bare 'Not Found' -- the function ran and "
            "rejected the path.",
            "Either MCP_SECRET in Vercel does not match the secret you just typed, "
            "or you have not redeployed since setting it. Vercel -> Deployments -> "
            "Redeploy, then run this again.",
        )
    if "vercel.com/login" in low or "authentication" in low:
        return (
            "Vercel's login wall answered instead of the app.",
            "Turn Vercel Authentication down to 'Only Preview Deployments' in "
            "Project -> Settings -> Deployment Protection. See gotcha 28.",
        )
    if status in (500, 502):
        return (
            f"HTTP {status} -- the Python function crashed on startup.",
            "Almost always a missing required env var. All of INSTAGRAM_ACCESS_TOKEN, "
            "FACEBOOK_APP_ID, FACEBOOK_APP_SECRET must be non-empty. Check the Vercel "
            "function logs for the pydantic error naming the field.",
        )
    return (f"HTTP {status}. First 200 chars: {text[:200]}", "Check the Vercel function logs.")


def tool_text(result):
    """Pull the human-readable text out of an MCP tools/call result."""
    out = []
    for item in (result or {}).get("content", []) or []:
        if isinstance(item, dict) and item.get("type") == "text":
            out.append(item.get("text", ""))
    return "\n".join(out)


def call_tool(url, name, args, req_id):
    """Run one tool. Returns (summary, why_it_failed, suggested_fix).

    The catch this function exists for: this server answers a FAILED Instagram
    call with a perfectly successful MCP response whose text happens to contain
    {"success": false, ...}. It does not set isError. So checking the MCP layer
    alone reports PASS on a dead token -- verified the hard way on 2026-12-23.
    The inner envelope is the only thing that tells the truth.
    """
    status, body = rpc(url, "tools/call", {"name": name, "arguments": args}, req_id)
    if status != 200 or not isinstance(body, dict):
        why, fixv = diagnose_non_200(status, body)
        return None, why, fixv
    if "error" in body:
        msg = body["error"].get("message", json.dumps(body["error"]))
        return None, f"the server returned an error: {msg}", None
    result = body.get("result", {})
    text = tool_text(result)
    if result.get("isError"):
        return None, f"the tool reported a failure: {text[:400]}", None

    # Unwrap the application-level envelope.
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return text.strip()[:90], None, None
    if not isinstance(payload, dict):
        return text.strip()[:90], None, None

    if payload.get("success") is False:
        return None, f"Instagram refused it: {payload.get('error') or text[:300]}", None

    data = payload.get("data")
    # validate_access_token succeeds at the MCP layer even for a dead token;
    # the verdict is data.valid.
    if isinstance(data, dict) and data.get("valid") is False:
        return None, (
            "the server was reached, but Instagram says the access token is not "
            "valid: " + str(data.get("error") or "no reason given")
        ), (
            "INSTAGRAM_ACCESS_TOKEN is empty, wrong, expired, or is a user token "
            "rather than a Page token. Regenerate it in the Graph API Explorer "
            "with  GET me/accounts?fields=name,id,access_token  and paste the "
            "Page token (the long one in the response), then Redeploy."
        )

    if isinstance(data, list):
        return f"{len(data)} item(s)", None, None
    if isinstance(data, dict):
        bits = [f"{k}={data[k]}" for k in ("username", "id", "name", "valid")
                if k in data]
        return (", ".join(bits) or "ok")[:90], None, None
    return (text.strip().replace("\n", " ") or "ok")[:90], None, None


def secret_from_clipboard():
    """Read the Windows clipboard. Returns the text, or None.

    Why this exists: many Windows terminals silently refuse a paste into a
    hidden getpass() prompt, which leaves you unable to enter the secret at
    all. Reading the clipboard sidesteps the prompt entirely.
    """
    try:
        import subprocess
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            capture_output=True, text=True, timeout=15,
        )
        return (out.stdout or "").strip() or None
    except Exception:
        return None


def looks_like_secret(s):
    return bool(s) and 32 <= len(s) <= 200 and all(
        c in "0123456789abcdefABCDEF" for c in s
    )


def main():
    secret = sys.argv[1].strip() if len(sys.argv) > 1 else None

    if not secret:
        clip = secret_from_clipboard()
        if looks_like_secret(clip):
            secret = clip
            print(f"{DIM}Using the secret on your clipboard "
                  f"({len(clip)} hex characters). Not shown, not saved.{RESET}")
        else:
            if clip is not None:
                print(f"{YELLOW}The clipboard does not hold a secret{RESET} "
                      f"(expected 64 hex characters, found "
                      f"{len(clip) if clip else 0}).")
            print("Copy your MCP_SECRET to the clipboard and run this again,")
            print("or pass it directly:  python verify-instagram-connector.py <secret>")
            print("\nTo put it back on the clipboard, in PowerShell:")
            print('  Set-Clipboard "<your 64-character secret>"')
            try:
                secret = getpass.getpass("\nOr type it here (hidden): ").strip()
            except Exception:
                secret = None

    if not secret:
        print(f"{RED}No secret given. Nothing to test.{RESET}")
        return 2

    url = f"{HOST}/{secret}/mcp"
    print(f"\nTesting {HOST}/<your-secret>/mcp\n")

    # ---- 1. the deployment answers at all -------------------------------
    print("1. Deployment and secret")
    status, body = rpc(
        url,
        "initialize",
        {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "verify-instagram-connector", "version": "1.0"},
        },
    )
    if status != 200 or not isinstance(body, dict) or "result" not in body:
        why, fixv = diagnose_non_200(status, body)
        fail("MCP handshake", why, fixv)
        print(f"\n{RED}Stopping -- nothing else can pass until this does.{RESET}\n")
        return 1
    info = body["result"].get("serverInfo", {})
    ok("MCP handshake", f"{info.get('name', '?')} v{info.get('version', '?')}")

    # ---- 2. the tools are all there -------------------------------------
    print("\n2. Tools exposed")
    status, body = rpc(url, "tools/list", {}, 2)
    if status != 200 or not isinstance(body, dict) or "result" not in body:
        why, fixv = diagnose_non_200(status, body)
        fail("tools/list", why, fixv)
    else:
        names = {t["name"] for t in body["result"].get("tools", [])}
        missing = EXPECTED_TOOLS - names
        if missing:
            fail("tools/list", f"{len(names)} tools, missing {sorted(missing)}",
                 "The deployed commit is older than the fork. Redeploy from main.")
        else:
            ok("tools/list", f"all {len(EXPECTED_TOOLS)} tools present")

    # ---- 3. the access token --------------------------------------------
    print("\n3. Instagram access token")
    text, why, fixv = call_tool(url, "validate_access_token", {}, 3)
    if why:
        fail("validate_access_token", why, fixv or
             "INSTAGRAM_ACCESS_TOKEN is wrong, expired, or is a user token rather "
             "than a Page token. Regenerate it from the Graph API Explorer with "
             "GET me/accounts?fields=name,id,access_token and paste the Page token.")
    else:
        ok("validate_access_token", text)

    # ---- 4. reading the account ------------------------------------------
    print("\n4. Reading the account")
    text, why, fixv = call_tool(url, "get_profile_info", {}, 4)
    if why:
        fail("get_profile_info", why, fixv or
             "If it says the business account id is not configured, set "
             "INSTAGRAM_BUSINESS_ACCOUNT_ID to 17841401257298725 and redeploy. "
             "Otherwise the token is missing the instagram_basic scope.")
    else:
        ok("get_profile_info", text)

    text, why, fixv = call_tool(url, "get_media_posts", {"limit": 5}, 5)
    if why:
        fail("get_media_posts", why, fixv or
             "Needs instagram_basic on the right account. Check the Granular Scopes "
             "table in the Access Token Debugger, not the flat Scopes line.")
    else:
        ok("get_media_posts", text)

    # ---- 5. the DMs, which is the whole point ----------------------------
    print("\n5. Direct messages  (the reason this connector exists)")
    text, why, fixv = call_tool(url, "get_conversations", {"limit": 5}, 6)
    if why:
        low = why.lower()
        if "temporarily unavailable" in low or "#2" in why or "permission" in low:
            warn("get_conversations",
                 "The API refused, and steps 3 and 4 passed. That pattern means the "
                 "Instagram-side toggle, not the deployment.",
                 "Instagram app -> Settings -> Messages and story replies -> Message "
                 "controls -> Connected Tools -> Allow Access to Messages. It fails "
                 "silently with exactly this error when off. See gotcha in CLAUDE.md.")
        else:
            fail("get_conversations", why, fixv or
                 "Token needs instagram_manage_messages, and the Page must be the one "
                 "linked to sfoox_beats (321458251710604).")
    else:
        ok("get_conversations", text)

    # ---- verdict ----------------------------------------------------------
    print(f"\n{'-' * 62}")
    if _failed == 0:
        print(f"{GREEN}Everything passed.{RESET} The connector is live and working.")
        print("Add it in Claude: Settings -> Connectors -> Add custom connector")
        print(f"  name: Instagram")
        print(f"  URL:  {HOST}/<your-secret>/mcp")
        print(f"\n{DIM}Treat that URL like a password -- it is the only thing")
        print(f"standing between the internet and your Instagram inbox.{RESET}\n")
        return 0
    print(f"{RED}{_failed} check(s) failed{RESET}, {_passed} passed. "
          f"Fix the first FAIL above and run this again.\n")
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
