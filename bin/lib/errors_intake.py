"""Intake for bin/errors-watch: parse, key and sanitize #errors posts.

Post text is untrusted. This module owns the problem key, so bash reads the key and
never computes one. Run as `python3 -I`. Stdlib only.

    parse                         stdin: one Discord page (JSON array). stdout: JSONL records.
    prompt --records F --nonce N  the fenced data block for the handler prompt.
    owner-text --records F        the owner excerpt: link plus sanitized fields.
"""

import argparse
import hashlib
import json
import os
import re
import sys

KNOWN_WEBHOOK_ID = os.environ.get("EW_WEBHOOK_ID") or "1557926111722348617"
GUILD_ID = "399119059771195392"
CHANNEL_ID = "1557165432967012393"
ALLOWED_CONTEXT_KEYS = ("error", "message", "exception", "file", "line", "sql", "query", "trace")
PAIR_RE = re.compile(r'"(' + "|".join(ALLOWED_CONTEXT_KEYS) + r')"\s*:\s*("(?:[^"\\]|\\.)*"|-?\d+)')
PR_RE = re.compile(r"(?:PR #|/pull/)(\d+)")
PL_RE = re.compile(r"jsb-port-pl-(\d+)")
# bin/post-plan-fail-dm prefixes "Nobody re-ran it within N min, ..." to a held failure message.
SLUG_RE = re.compile(
    r"\A(?:Nobody re-ran it within \d+ min, so this one needs you\. )?"
    r"(?:skip-fixer ([a-z0-9-]+):"
    r"|post-plan-now: run FAILED on branch ([A-Za-z0-9][A-Za-z0-9._/-]{2,80}) \(exit "
    r"|([A-Za-z0-9][A-Za-z0-9._/-]{2,80}) did not ship\.)"
)
# No session can fix these: a usage cap, or a promotion that waits for a green push run.
OWNER_DIRECT_RE = re.compile(r"\A(?:usage-gate|IBL5 promotion held 4h): ")
OWN_PREFIX = "errors-watch: "
JOIN_WINDOW_S = 5
# bin/discord-dm --chunk marks the second and later parts of a split message.
CHUNK_RE = re.compile(r"\A\((\d+)/(\d+)\): ")
PHP_TITLE_RE = re.compile(r"^[A-Z][A-Za-z]+: ([a-z0-9_.-]{1,40})$")

CONTENT_CAP = 4000
DESCRIPTION_CAP = 500
VALUE_CAP = 400
OWNER_CAP = 1500
OWNER_FULL_POSTS = 20
OWNER_MAX_POSTS = 200


def first_embed(msg):
    embeds = msg.get("embeds") or []
    return embeds[0] if embeds and isinstance(embeds[0], dict) else {}


def known_author(msg):
    if str(msg.get("webhook_id", "")) != KNOWN_WEBHOOK_ID:
        return False
    return True


def decode_value(value):
    if value.startswith('"'):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def context_pairs(embed):
    """Only the allowlisted context keys ever leave the embed."""
    raw = ""
    for field in embed.get("fields") or []:
        if field.get("name") == "Context":
            raw = str(field.get("value") or "")
    if not raw:
        return {}
    text = re.sub(r"\A\s*```(?:json)?\s*", "", raw)
    text = re.sub(r"\s*```\s*\Z", "", text)
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            return {}
        pairs = {k: data[k] for k in ALLOWED_CONTEXT_KEYS if k in data}
    except ValueError:
        # The sender cuts Context at 1000 chars, so keep only whole allowlisted pairs.
        pairs = {m.group(1): m.group(2) for m in PAIR_RE.finditer(text)}
        pairs = {k: decode_value(v) for k, v in pairs.items()}
    out = {}
    for key, value in pairs.items():
        if not isinstance(value, str):
            value = json.dumps(value)
        out[key] = value[:VALUE_CAP]
    return out


def shape_of(msg):
    content = str(msg.get("content") or "")
    if content:
        return "plain"
    if PHP_TITLE_RE.match(str(first_embed(msg).get("title") or "")):
        return "php"
    return "other"


def fields_of(msg, shape):
    embed = first_embed(msg)
    title = str(embed.get("title") or "")
    description = str(embed.get("description") or "")[:DESCRIPTION_CAP]
    content = str(msg.get("content") or "")[:CONTENT_CAP]
    if shape == "plain":
        return {"content": content}
    if shape == "other":
        return {"content": content, "title": title[:DESCRIPTION_CAP], "description": description}
    return {"title": title, "description": description, "context": context_pairs(embed)}


def slugify(key):
    return re.sub(r"[^a-z0-9-]", "-", key.lower())[:60]


def raw_key(shape, text, channel):
    if shape == "php":
        return "php-" + channel
    # The opening words name the problem. A PR number later in the text only describes it.
    match = SLUG_RE.search(text)
    if match:
        return "slug-" + next(g for g in match.groups() if g)
    match = re.search(r"\AAutomouse run (\d+) skipped plans", text)
    if match:
        return "automouse-run-" + match.group(1)
    match = re.search(r"\AProduction deploy FAILED at step: (.+)", text)
    if match:
        return "ci-deploy-" + re.sub(r"[^a-z0-9]+", "-", match.group(1).strip().lower())
    # The rerun step broke. No red period covers that, so it gets a handler.
    if text.startswith("IBL5 master red: the automatic rerun step failed"):
        return "ci-master-rerun"
    if re.search(r"\AIBL5 master red(?: 4h)?: ", text):
        return "ci-master-red"
    if text.startswith("IBL5 smoke "):
        return "ci-smoke"
    if text.startswith("Weekly mutation testing"):
        return "ci-mutation-weekly"
    match = PR_RE.search(text)
    if match:
        return "pr-" + match.group(1)
    match = PL_RE.search(text)
    if match:
        return "pl-" + match.group(1)
    # The last applied migration (a file name or "unknown") is deploy state, not the problem.
    line = re.sub(r"(last applied migration: )\S+?(?=\.?(?:\s|$))", r"\g<1>0", text.split("\n", 1)[0])
    # A commit SHA (7 to 40 hex) goes before the digit pass, which would leave its letters in the key.
    line = re.sub(r"\b[0-9a-f]{7,40}\b", "0", line)
    # main.yml writes "unknown" for the live SHA when it cannot read the server.
    line = re.sub(r"\bSHA unknown\b", "SHA 0", line)
    line = re.sub(r"\d+", "0", line)
    return "h-" + hashlib.sha1(line.encode("utf-8")).hexdigest()[:12]


def aliases_of(shape, text, key):
    """Every key the text names. The watcher checks each one against the keys a run owns."""
    found = [key]
    if shape != "php":
        found += ["pr-" + n for n in PR_RE.findall(text)] + ["pl-" + n for n in PL_RE.findall(text)]
    return list(dict.fromkeys(found))


def record_of(msg):
    shape = shape_of(msg)
    fields = fields_of(msg, shape)
    content = str(msg.get("content") or "")
    title_match = PHP_TITLE_RE.match(fields["title"]) if shape == "php" else None
    channel = title_match.group(1) if title_match else ""
    parts = (content, fields.get("title"), fields.get("description"))
    text = content if shape == "plain" else "\n".join(v for v in parts if v)
    first_line = content.split("\n", 1)[0].replace("\t", " ").replace("\r", " ")
    key = slugify(raw_key(shape, text, channel))
    return {
        "id": str(msg["id"]),
        "ts": ((int(msg["id"]) >> 22) + 1420070400000) // 1000,
        "shape": shape,
        "owner_direct": bool(OWNER_DIRECT_RE.search(content)),
        "handler_prefix": content.startswith(OWN_PREFIX),
        "key": key,
        "aliases": aliases_of(shape, text, key),
        "first60": first_line[:60],
        "fields": fields,
    }


def join_split(records):
    """bin/discord-dm --chunk sends part 1 bare and marks parts 2..N as "(k/N): ".

    A part joins the one record that can own it: for part 2, the only bare plain post in the
    window with no parts yet; for part k, the only record holding parts 1 to k-1 of N. A part
    with no owner, or with two possible owners, joins nothing and gets stray_part, so the
    watcher sends it to the owner and never starts a session on a fragment.
    """
    joined = []
    for record in records:
        record["stray_part"] = False
        match = CHUNK_RE.match(record["fields"]["content"]) if record["shape"] == "plain" else None
        if not match:
            record["_part"], record["_total"], record["_last"] = 1, None, record["ts"]
            joined.append(record)
            continue
        part, total = int(match.group(1)), int(match.group(2))
        owners = [
            r
            for r in joined
            if r["shape"] == "plain"
            and not r["stray_part"]
            and r["_part"] == part - 1
            and r["_total"] == (None if part == 2 else total)
            and record["ts"] - r["_last"] <= JOIN_WINDOW_S
        ]
        if len(owners) == 1 and 2 <= part <= total:
            owner = owners[0]
            owner["fields"]["content"] += "\n" + record["fields"]["content"]
            owner.setdefault("ids", []).append(record["id"])
            owner["_part"], owner["_total"], owner["_last"] = part, total, record["ts"]
        else:
            record["stray_part"] = True
            record["_part"], record["_total"], record["_last"] = None, None, record["ts"]
            joined.append(record)
    for record in joined:
        for name in ("_part", "_total", "_last"):
            del record[name]
        if record.get("ids"):
            # A PR link can sit in a later part, so key the whole joined post.
            text = record["fields"]["content"]
            record["key"] = slugify(raw_key("plain", text, ""))
            record["aliases"] = aliases_of("plain", text, record["key"])
    return joined


def cmd_parse(_args):
    page = json.load(sys.stdin)
    if not isinstance(page, list):
        raise SystemExit("errors_intake: the Discord page is not a JSON array")
    records = [record_of(msg) for msg in page if known_author(msg)]
    records.sort(key=lambda r: int(r["id"]))
    for record in join_split(records):
        print(json.dumps(record))


def load_records(path):
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def cmd_prompt(args):
    for record in load_records(args.records):
        print("<<<POST-" + args.nonce)
        print(json.dumps({"id": record["id"], "shape": record["shape"], "fields": record["fields"]}, indent=2))
        print("POST-" + args.nonce + ">>>")


def cmd_owner_text(args):
    # An error storm can hold hundreds of posts. Past OWNER_FULL_POSTS only the link goes out,
    # and past OWNER_MAX_POSTS only a count, so the message stays far below ARG_MAX.
    records = load_records(args.records)
    for index, record in enumerate(records):
        link = "https://discord.com/channels/%s/%s/%s" % (GUILD_ID, CHANNEL_ID, record["id"])
        if index >= OWNER_MAX_POSTS:
            print("... and %d more posts in #errors." % (len(records) - index))
            return
        if index >= OWNER_FULL_POSTS:
            print(link)
            continue
        lines = [link]
        for name, value in record["fields"].items():
            if name == "context":
                lines.extend("%s: %s" % (k, v) for k, v in value.items())
            elif value:
                lines.append(str(value))
        print("\n".join(lines)[:OWNER_CAP])


def main():
    parser = argparse.ArgumentParser(prog="errors_intake")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("parse").set_defaults(func=cmd_parse)
    prompt = sub.add_parser("prompt")
    prompt.add_argument("--records", required=True)
    prompt.add_argument("--nonce", required=True)
    prompt.set_defaults(func=cmd_prompt)
    owner = sub.add_parser("owner-text")
    owner.add_argument("--records", required=True)
    owner.set_defaults(func=cmd_owner_text)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
