"""The fence round a live proof session. bin/proof-run is its command line.

A session presses buttons on one worktree's own Docker stack and nothing else. No subcommand
reaches production, the main stack's database, gh, git push or ssh. Every call checks the slug
three ways. Every write checks first that mail and Discord cannot leave the machine, and a check
that cannot run counts as a failed check.

Exit codes: 0 ok, 1 the browser, sql or script run failed, 2 refused, 3 not safe or not up.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DB_NAME = "iblhoops_ibl5"
MAILPIT_HOST = "ibl5-mailpit"
MAX_ROWS = 200
MAX_LINE = 2000
BROWSER_TIMEOUT = 300
CALL_TIMEOUT = 120
_NAME_RE = re.compile(r"^[a-z0-9-]{1,40}$")
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,80}$")
_CLI_ROOTS = ("ibl5/scripts", "ibl5/bin")
_DISCORD_CONFIG = "ibl5/config/discord.config.php"
_WEBHOOK_FILES = ("ibl5/config.local.php", "ibl5/config.php", "ibl5/config/config.local.php",
                  "ibl5/config/logging.config.php")
_WEBHOOK_RE = re.compile(r"discord_webhook_url[\"']?\s*\]?\s*(?:=>|=|,)\s*[\"'][^\"']+[\"']")
_SYSTEM_DBS = r"mysql|performance_schema|sys"
_REFUSED_SQL = re.compile(
    r"\bGRANT\b|\bREVOKE\b|\b(?:DROP|CREATE|ALTER)\s+(?:DATABASE|SCHEMA|USER)\b|\bINTO\s+(?:OUTFILE|DUMPFILE)\b"
    r"|\bLOAD_FILE\b|\bLOAD\s+(?:DATA|XML)\b|\bSET\s+(?:GLOBAL|PASSWORD)\b|\bINSTALL\b|\bPREPARE\b"
    r"|/\*!|\\|^\s*(?:USE|system|source|tee|pager|delimiter|connect)\b"
    rf"|`?\b(?:{_SYSTEM_DBS})\b`?\s*\.", re.I | re.M)
_SQL_TOKEN = re.compile(
    r"(?P<text>'(?:[^'\\]|'')*'|\"(?:[^\"\\]|\"\")*\")|(?P<name>`[^`]*`)"
    r"|(?P<comment>--(?=\s|$)|#|/\*)", re.M)
_QUALIFIED = re.compile(
    r"\b(?:FROM|JOIN|INTO|UPDATE|TABLE|VIEW|TRUNCATE|DELETE|REFERENCES|EXISTS|ON|,)\s*"
    r"`?([A-Za-z0-9_$]+)`?\s*\.\s*`?([A-Za-z0-9_$*]+)", re.I)
_THREE_PART = re.compile(r"`?([A-Za-z0-9_$]+)`?\s*\.\s*`?[A-Za-z0-9_$]+`?\s*\.\s*`?[A-Za-z0-9_$*]+")
_READ_START = re.compile(r"^\s*(?:SELECT|SHOW|CHECKSUM|DESCRIBE|EXPLAIN|WITH)\b", re.I)


class Refused(Exception):
    """The call is outside the fence. Exit 2."""


class NotSafe(Exception):
    """The stack is down, or something could leave the machine. Exit 3."""


def _run(argv, *, stdin=None, timeout=CALL_TIMEOUT) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, input=stdin, capture_output=True, text=True,
                              errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, "", "timed out")
    except OSError as exc:
        return subprocess.CompletedProcess(argv, 127, "", type(exc).__name__)


# ---------------------------------------------------------------- arming and names

def armed_slug(worktree: Path, env=os.environ) -> tuple[str, Path]:
    """The one slug this call may touch, and the out dir. Never read from argv."""
    raw = env.get("PROOF_RUN_OUT") or ""
    out_dir = Path(raw)
    if not raw or not out_dir.is_absolute() or not (out_dir / "fence.json").is_file():
        raise Refused("not armed")
    try:
        filed = json.loads((out_dir / "fence.json").read_text())["slug"]
    except (ValueError, KeyError, TypeError) as exc:
        raise Refused("not armed") from exc
    top = _run(["git", "-C", str(worktree), "rev-parse", "--show-toplevel"])
    real = os.path.basename(top.stdout.strip()) if top.returncode == 0 else ""
    if not real or not (real == env.get("PROOF_RUN_SLUG") == filed) or not _SLUG_RE.match(real):
        raise Refused("slug mismatch")
    dirs = _run(["git", "-C", str(worktree), "rev-parse", "--path-format=absolute", "--git-dir",
                 "--git-common-dir"]).stdout.split("\n")
    if len(dirs) >= 2 and dirs[0] == dirs[1] and (worktree / "bin/wt-new").exists():
        raise Refused("the main checkout has no proof stack")
    return real, out_dir


def containers(slug: str) -> dict[str, str]:
    """Service to running container name, from the worktree's own compose project."""
    label = _run(["docker", "inspect", f"ibl5-php-{slug}", "--format",
                  '{{index .Config.Labels "com.docker.compose.project"}}'])
    project = label.stdout.strip() if label.returncode == 0 else ""
    out = _run(["docker", "compose", "-p", project or f"ibl5-{slug}", "ps", "--format", "json"])
    found: dict[str, str] = {}
    text = out.stdout.strip() if out.returncode == 0 else ""
    try:
        rows = json.loads(text) if text.startswith("[") else [
            json.loads(ln) for ln in text.splitlines() if ln.strip()]
    except ValueError:
        rows = []
    for row in rows:
        name = str(row.get("Name") or "")
        if row.get("State") == "running" and name.endswith(f"-{slug}"):
            found[str(row.get("Service"))] = name
    if not {"php", "db"} <= set(found):
        raise NotSafe("stack not running")
    return found


# ---------------------------------------------------------------- outbound block

def check_outbound(worktree: Path, php: str) -> None:
    """Raise NotSafe when mail or Discord could leave the machine. No owner file is touched."""
    if (worktree / _DISCORD_CONFIG).exists():
        raise NotSafe("outbound discord: a Discord config file is present")
    for rel in _WEBHOOK_FILES:
        path = worktree / rel
        if not path.exists():
            continue
        try:
            text = path.read_text(errors="replace")
        except OSError as exc:
            raise NotSafe("outbound discord: a config file cannot be read") from exc
        live = "\n".join(ln for ln in text.splitlines() if not re.match(r"\s*(//|#|\*)", ln))
        if _WEBHOOK_RE.search(live):
            raise NotSafe("outbound discord: a webhook address is set")
    transport = _run(["docker", "exec", php, "printenv", "MAIL_TRANSPORT"]).stdout.strip()
    if transport != "log":
        host = _run(["docker", "exec", php, "printenv", "MAIL_SMTP_HOST"]).stdout.strip()
        if transport != "smtp" or host != MAILPIT_HOST:
            raise NotSafe("outbound email: mail is not caught locally")
    route = _run(["docker", "exec", php, "php", "-r",
                  'exit(@fsockopen("discord.com",443,$e,$s,3)?1:0);'])
    if route.returncode != 0:
        raise NotSafe("outbound network: the php container can reach the internet")


def preflight(worktree: Path, slug: str) -> dict[str, str]:
    names = containers(slug)
    if sql_exec(names["db"], "SELECT 1;").returncode != 0:
        raise NotSafe("database not answering")
    check_outbound(worktree, names["php"])
    return names


# ---------------------------------------------------------------- the closed network

def network_name(slug: str) -> str:
    return f"ibl5-proof-{slug}"


def _networks_of(container: str) -> list[str]:
    out = _run(["docker", "inspect", container, "--format",
                "{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}"])
    return out.stdout.split() if out.returncode == 0 else []


def network_up(slug: str, names: dict[str, str]) -> bool:
    """Make sure the closed network is there with the web container on it. True when made here."""
    net = network_name(slug)
    look = ["docker", "network", "inspect", net, "--format", "{{.Internal}}"]
    made = False
    if _run(look).stdout.strip() != "true":
        made = _run(["docker", "network", "create", "--internal", net]).returncode == 0
        if _run(look).stdout.strip() != "true":
            if made:
                network_down(slug)
            raise NotSafe("no closed network")
    for service, alias in (("php", f"{slug}.localhost"), ("db", "db")):
        if net not in _networks_of(names[service]):
            _run(["docker", "network", "connect", "--alias", alias, "--alias", service, net,
                  names[service]])
    return made


def network_down(slug: str, names: dict[str, str] | None = None) -> None:
    net = network_name(slug)
    for name in (names or {}).values():
        _run(["docker", "network", "disconnect", "-f", net, name])
    _run(["docker", "network", "rm", net])


def isolate(slug: str) -> None:
    """Move a stack the harness itself started onto the closed network, with no way out.

    Only run_live calls this, and only on a stack this run started. A user's stack keeps its
    networks and fails check_outbound instead.
    """
    names = containers(slug)
    network_up(slug, names)
    net = network_name(slug)
    for service in ("php", "db"):
        for other in _networks_of(names[service]):
            if other != net:
                _run(["docker", "network", "disconnect", other, names[service]])


# ---------------------------------------------------------------- sql

def sql_exec(db: str, text: str) -> subprocess.CompletedProcess:
    # MYSQL_PWD goes in as the container's own root password, which the compose file fixes.
    return _run(["docker", "exec", "-i", "-e", "MYSQL_PWD=root", db, "mariadb", "-uroot", "-N",
                 "-B", DB_NAME], stdin=text)


def check_sql(sql: str, mode: str) -> str:
    """The statement text, or Refused."""
    body = sql.strip()
    if not body:
        raise Refused("empty sql")
    # One left-to-right pass, so a quote inside a comment can't pair with a later one and hide text.
    if any(m.group("comment") for m in _SQL_TOKEN.finditer(body)):
        raise Refused("sql comments are outside the fence")
    bare = _SQL_TOKEN.sub(lambda m: m.group(0) if m.group("name") else "''", body)
    if _REFUSED_SQL.search(bare):
        raise Refused("sql outside the fence")
    allowed = {DB_NAME} | ({"information_schema"} if mode == "ro" else set())
    for m in _QUALIFIED.finditer(bare):
        # `FROM a.b` names a database. `ON t.col` and `, t.col` name a table alias.
        word = m.group(0).split()[0].upper()
        if not word.startswith(("ON", ",")) and m.group(1).lower() not in allowed:
            raise Refused("sql names another database")
    for m in _THREE_PART.finditer(bare):
        if m.group(1).lower() not in allowed:
            raise Refused("sql names another database")
    if mode == "ro":
        if ";" in bare.rstrip().rstrip(";") or not _READ_START.match(bare):
            raise Refused("sql ro takes one read statement")
        return body.rstrip().rstrip(";")
    return body


def wrap_ro(body: str) -> str:
    return ("SET SESSION TRANSACTION READ ONLY; START TRANSACTION READ ONLY;\n"
            f"{body};\nROLLBACK;")


def run_sql_ro(slug: str, sql: str) -> list[list[str]]:
    """Read rows for the harness itself. It does not go through the session."""
    out = sql_exec(containers(slug)["db"], wrap_ro(check_sql(sql, "ro")))
    if out.returncode != 0:
        raise NotSafe("sql read failed")
    return [ln.split("\t") for ln in out.stdout.splitlines()]


# ---------------------------------------------------------------- subcommands

def _cap(text: str) -> str:
    lines = [ln[:MAX_LINE] for ln in text.splitlines()]
    more = [f"... {len(lines) - MAX_ROWS} more lines"] if len(lines) > MAX_ROWS else []
    return "\n".join(lines[:MAX_ROWS] + more)


def _browser_report(text: str) -> str:
    """The useful part of Playwright's JSON report: each test, its status, errors and output."""
    try:
        data = json.loads(text)
    except ValueError:
        return text
    lines = [f"error: {e.get('message')}" for e in data.get("errors") or []]
    stack = list(data.get("suites") or [])
    while stack:
        suite = stack.pop()
        stack += suite.get("suites") or []
        for spec in suite.get("specs") or []:
            for res in (r for t in spec.get("tests") or [] for r in t.get("results") or []):
                lines.append(f"{res.get('status')}: {spec.get('title')}")
                lines += [f"  error: {e.get('message')}" for e in res.get("errors") or []]
                lines += [f"  out: {o.get('text', '').rstrip()}" for o in res.get("stdout") or []]
    return "\n".join(lines) or "no test ran"


def browser_argv(worktree: Path, slug: str, out_dir: Path, name: str, image: str) -> list[str]:
    modules = os.path.realpath(worktree / "ibl5/node_modules")
    return ["docker", "run", "--rm", "--network", network_name(slug), "--user", "pwuser",
            "-e", "HOME=/tmp", "--read-only", "--tmpfs", "/tmp:exec", "--cap-drop", "ALL",
            "-v", f"{out_dir}/scripts:/work/scripts:ro",
            "-v", f"{worktree}/ibl5/tests/e2e/helpers:/work/helpers:ro",
            "-v", f"{modules}:/work/node_modules:ro",
            "-e", f"BASE_URL=http://{slug}.localhost/ibl5/", "-w", "/work", image,
            "npx", "--no-install", "playwright", "test", f"/work/scripts/{name}.spec.ts",
            "--config=/work/scripts/playwright.config.js", "--reporter=json",
            "--output=/tmp/results"]


def _config_js(slug: str) -> str:
    """Chromium sends every *.localhost name to itself, so the config maps it to the web container."""
    return ("module.exports = { testDir: '/work/scripts', timeout: 60000, workers: 1, retries: 0,\n"
            f"  use: {{ baseURL: 'http://{slug}.localhost/ibl5/', browserName: 'chromium',\n"
            f"    launchOptions: {{ args: ['--host-resolver-rules=MAP {slug}.localhost php'] }} }} }};\n")


def cmd_browser(worktree, slug, out_dir, args) -> int:
    script = out_dir / "scripts" / f"{args.name}.spec.ts"
    if not _NAME_RE.match(args.name) or not script.is_file():
        raise Refused("no such script")
    names = preflight(worktree, slug)
    tag = _run([str(worktree / "bin/playwright-image-tag"), str(worktree / "ibl5/package.json")])
    image = tag.stdout.strip()
    if tag.returncode != 0 or not image \
            or _run(["docker", "image", "inspect", image, "--format", "ok"]).returncode != 0:
        raise NotSafe("no browser image")
    made = network_up(slug, names)
    try:
        (out_dir / "scripts/playwright.config.js").write_text(_config_js(slug))
        out = _run(browser_argv(worktree, slug, out_dir, args.name, image), timeout=BROWSER_TIMEOUT)
    finally:
        if made:
            network_down(slug, names)
    print(_cap(_browser_report(out.stdout) if out.stdout.strip() else out.stderr))
    return 0 if out.returncode == 0 else 1


def cmd_put_script(worktree, slug, out_dir, args) -> int:
    if not _NAME_RE.match(args.name):
        raise Refused("bad script name")
    folder = out_dir / "scripts"
    folder.mkdir(exist_ok=True)
    (folder / f"{args.name}.spec.ts").write_text(sys.stdin.read())
    return 0


def cmd_sql(worktree, slug, out_dir, args) -> int:
    body = check_sql(args.sql, args.mode)
    if args.mode == "rw":
        db = preflight(worktree, slug)["db"]
        out = sql_exec(db, body)
    else:
        out = sql_exec(containers(slug)["db"], wrap_ro(body))
        # A one-number read is written to fence.log. The harness takes "rows before" from there.
        if out.returncode == 0 and re.fullmatch(r"\d{1,9}", out.stdout.strip()):
            args.count = int(out.stdout.strip())
    print(_cap(out.stdout if out.returncode == 0 else out.stderr))
    return 0 if out.returncode == 0 else 1


def cmd_cli(worktree, slug, out_dir, args) -> int:
    path = os.path.normpath(args.path)
    real = os.path.realpath(worktree / path)
    roots = [os.path.realpath(worktree / r) + os.sep for r in _CLI_ROOTS]
    if not path.startswith(tuple(r + "/" for r in _CLI_ROOTS)) or not os.path.isfile(real) \
            or not real.startswith(tuple(roots)):
        raise Refused("cli path outside ibl5/scripts and ibl5/bin")
    php = preflight(worktree, slug)["php"]
    out = _run(["docker", "exec", "-w", "/var/www/html/ibl5", "-e", "MAIL_TRANSPORT=log", php,
                "php", f"/var/www/html/{path}", *args.args])
    print(_cap(out.stdout + out.stderr))
    return 0 if out.returncode == 0 else 1


def cmd_preflight(worktree, slug, out_dir, args) -> int:
    preflight(worktree, slug)
    print("fence: ok")
    return 0


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="proof-run", allow_abbrev=False)
    sub = ap.add_subparsers(dest="sub", required=True)
    sub.add_parser("preflight").set_defaults(fn=cmd_preflight)
    for name, fn in (("put-script", cmd_put_script), ("browser", cmd_browser)):
        p = sub.add_parser(name)
        p.add_argument("name")
        p.set_defaults(fn=fn)
    p = sub.add_parser("sql")
    p.add_argument("mode", choices=("ro", "rw"))
    p.set_defaults(fn=cmd_sql)
    p = sub.add_parser("cli")
    p.add_argument("path")
    p.add_argument("args", nargs=argparse.REMAINDER)
    p.set_defaults(fn=cmd_cli)
    return ap


def _log(out_dir: Path, args, code: int) -> None:
    sql = getattr(args, "sql", None)
    line = {"ts": int(time.time()), "sub": args.sub,
            "name_or_path": getattr(args, "name", None) or getattr(args, "path", None)
            or getattr(args, "mode", ""), "exit": code,
            "sql_sha256": hashlib.sha256(sql.strip().encode()).hexdigest() if sql else "",
            "count": getattr(args, "count", None)}
    with open(out_dir / "fence.log", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(line) + "\n")


def main(argv=None, worktree: Path = REPO) -> int:
    args = _parser().parse_args(argv)     # argparse exits 2 on anything outside the closed set
    try:
        slug, out_dir = armed_slug(worktree)
    except Refused as exc:
        print(f"fence: {exc}", file=sys.stderr)
        return 2
    if args.sub == "sql":
        args.sql = sys.stdin.read()
    code = 3
    try:
        code = args.fn(worktree, slug, out_dir, args)
    except Refused as exc:
        print(f"fence: refused: {exc}", file=sys.stderr)
        code = 2
    except NotSafe as exc:
        print(f"fence: {exc}", file=sys.stderr)
    finally:
        with contextlib.suppress(OSError):
            _log(out_dir, args, code)
    return code


if __name__ == "__main__":
    sys.exit(main())
