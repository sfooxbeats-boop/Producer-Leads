"""
Add people to the Sfoox Beats campaign list (the list the beat emails go to).

    python add-beat-contact.py someone@example.com ig_username [--dry-run]

What it does, in order:
  1. checks the address looks like a real email
  2. skips it if it is already on the list, or if that person unsubscribed / bounced
  3. adds it to the live list the cloud mailer reads (Cloudflare KV `mailer:contacts`)
  4. reads the live list back to prove it was saved
  5. adds it to contacts-instagram.csv on this PC, so rebuilding the list keeps it

It never sends an email and never starts, stops or resumes a campaign.
No email address is stored in this repo (it is public).
"""
import csv, datetime, json, os, re, shutil, subprocess, sys, tempfile

SITE = r"C:\Users\KATANA\Desktop\Sfox Beats"           # has wrangler and the login
DATA = os.path.join(os.path.expanduser("~"), "SfooxBeatMail")
LOCAL = os.path.join(DATA, "contacts-instagram.csv")    # contacts*.csv is picked up by the mail tools
NAMESPACE = "df91a020308d46a69446c466096a7f9e"
EMAIL = re.compile(r"[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}")
NPX = shutil.which("npx.cmd") or shutil.which("npx")


def wrangler(*args):
    r = subprocess.run([NPX, "wrangler", "kv", "key", *args, "--namespace-id", NAMESPACE, "--remote"],
                       cwd=SITE, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    if r.returncode != 0:
        sys.exit(f"FAILED: Cloudflare said: {(r.stderr or r.stdout)[-400:]}")
    return r.stdout


def live_list():
    people = json.loads(wrangler("get", "mailer:contacts"))
    if not isinstance(people, list) or not people:
        sys.exit("FAILED: the live list came back empty or unreadable, so nothing was changed.")
    return people


def main():
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if len(args) != 2:
        sys.exit(__doc__)
    email, who = args[0].strip().strip(".").lower(), args[1].strip().lstrip("@")
    if not EMAIL.fullmatch(email):
        sys.exit("INVALID: that does not look like an email address")
    if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", who):
        sys.exit("INVALID: that does not look like an Instagram username")

    people = live_list()
    if email in people:
        print(f"ALREADY ON LIST: {email} ({len(people)} people)")
        return
    state = json.loads(wrangler("get", "mailer:state"))
    if email in state.get("unsubscribed", []) or email in state.get("bounced", []):
        print(f"SKIPPED: {email} unsubscribed or bounced before")
        return
    if "--dry-run" in sys.argv:
        print(f"WOULD ADD: {email} ({len(people)} -> {len(people) + 1} people)")
        return

    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as t:
        json.dump(people + [email], t)
    try:
        wrangler("put", "mailer:contacts", "--path", t.name)
    finally:
        os.unlink(t.name)

    new = not os.path.exists(LOCAL)
    with open(LOCAL, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["Name", "Email", "Added on", "Unsubscribed"])
        w.writerow([who, email, datetime.date.today().isoformat(), "no"])

    after = live_list()
    if email not in after or len(after) != len(people) + 1:
        sys.exit(f"CHECK: saved, but the live list does not show it yet ({len(after)} people). Look again in a minute.")
    print(f"ADDED: {email} ({len(people)} -> {len(after)} people)")


if __name__ == "__main__":
    main()
