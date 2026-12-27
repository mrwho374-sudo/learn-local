"""Local and standalone lesson transport. Python 3.10+, standard library only."""

import base64
import html
import json
import mimetypes
import os
import re
import secrets
import sys
import time
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import unquote, urlsplit

USAGE = (
    "lesson.py env | init|serve|status|wait|reply|sync|bundle COURSE_DIR "
    "[seconds | eventID textFile [reload] | payloadFile|- | outHtml]"
)
sys.stdout.reconfigure(encoding="utf-8")


def probe_env():
    markers = (
        "SSH_CONNECTION",
        "SSH_CLIENT",
        "CODESPACES",
        "CLOUD_SHELL",
        "KUBERNETES_SERVICE_HOST",
        "REMOTE_CONTAINERS",
        "GITPOD_WORKSPACE_ID",
        "REPL_ID",
        "DEVPOD",
        "WSL_DISTRO_NAME",
    )
    hints = [name.lower() for name in markers if os.environ.get(name)]
    for path, marker in [
        ("/.dockerenv", "docker"),
        ("/run/.containerenv", "container"),
    ]:
        if Path(path).exists():
            hints.append(marker)
    gui = sys.platform in ("darwin", "win32") or bool(
        os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")
    )
    return {
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "has_gui_display": gui,
        "remote_hints": hints,
        "likely_remote": bool(set(hints) - {"wsl_distro_name"})
        or (sys.platform.startswith("linux") and not gui),
        "note": "Heuristic only. Display, browser reachability and port forwarding are not verified.",
    }


if sys.argv[1:] == ["env"]:
    print(json.dumps(probe_env()))
    sys.exit()
if len(sys.argv) < 3:
    sys.exit(USAGE)
cmd, folder, *args = sys.argv[1:]
base = Path(folder).resolve()
site = base / "page"
data = base / "record"
lock = Lock()
if site.resolve() != site or data.resolve() != data:
    sys.exit("Expected ordinary page and record directories")


def put(path, obj):
    tmp = path.with_suffix(".tmp-" + secrets.token_hex(5))
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf8")
    tmp.replace(path)


def read(path, default=None):
    return json.loads(path.read_text("utf8")) if path.exists() else default


def pending():
    for p in sorted(data.glob("q-*.json")):
        if not (data / ("a-" + p.name[2:])).exists():
            return read(p)
    return None


def current():
    return read(data / "state.json", {})


def output(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def parse_sync_payload(text):
    text = text.replace("\r\n", "\n")
    if text.startswith("{"):
        obj = json.loads(text)
    else:
        block = re.search(
            r"\[learn-local-sync\](.*)\[/learn-local-sync\]", text, re.DOTALL
        )
        if block:
            text = block[1].strip()
        obj = {}
        labels = list(
            re.finditer(
                r"^(?:状态快照|State)[ \t]*[:：]", text, re.MULTILINE | re.IGNORECASE
            )
        )
        if labels:
            label = labels[-1]
            obj["state"] = json.loads(text[label.end() :].strip())
            text = text[: label.start()]
        q = re.search(
            r"^(?:回答/追问|Question/Answer|Answer/Question)[ \t]*[:：](.*)",
            text,
            re.MULTILINE | re.IGNORECASE | re.DOTALL,
        )
        if q:
            obj["question"] = q[1]
    q = obj.get("question", "")
    state = obj.get("state")
    if not isinstance(q, str) or ("state" in obj and not isinstance(state, dict)):
        raise ValueError("Expected a text question and/or an object state")
    if not q.strip() and state is None:
        raise ValueError("Empty packet")
    json.dumps(obj, allow_nan=False, ensure_ascii=False).encode()
    return q.strip(), state


def asset(ref, parent=site):
    path = unquote(urlsplit(ref).path)
    if (
        not path
        or path.startswith(("/", "\\"))
        or ":" in path
        or re.match(r"^(?:\w+:|//)", ref)
    ):
        sys.exit(f"Expected a relative lesson asset: {ref}")
    f = (parent / path).resolve()
    if not f.is_relative_to(site) or not f.is_file():
        sys.exit(f"Missing asset or outside page/: {ref}")
    return f


def inline_url(ref, parent=site):
    if ref.startswith(("#", "data:")):
        return ref
    f = asset(ref, parent)
    mime = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
    return "data:" + mime + ";base64," + base64.b64encode(f.read_bytes()).decode()


def css_urls(css, parent):
    if re.search(r"@import\b", css, re.IGNORECASE):
        sys.exit("Use local stylesheet links instead of CSS @import")
    return re.sub(
        r"""url\(\s*(['"]?)(.*?)\1\s*\)""",
        lambda m: 'url("' + inline_url(m[2], parent) + '")',
        css,
        flags=re.IGNORECASE,
    )


def attrs_html(attrs):
    return "".join(
        " " + k + ('="' + html.escape(v, quote=True) + '"' if v is not None else "")
        for k, v in attrs.items()
    )


class BundleParser(HTMLParser):
    """Replace tags in the original source, never text inside JS or HTML comments."""

    def __init__(self, source, bridge):
        super().__init__(convert_charrefs=False)
        self.source, self.bridge = source, bridge
        self.starts = [0] + [m.end() for m in re.finditer("\n", source)]
        self.edits = []
        self.viewport = self.connected = False
        self.head = 0
        self.body_end = len(source)
        self.script = None
        self.in_style = False

    def source_offset(self):
        line, col = self.getpos()
        return self.starts[line - 1] + col

    def handle_decl(self, decl):
        self.head = self.source_offset() + len(decl) + 3

    def handle_starttag(self, tag, pairs):
        a = dict(pairs)
        pos = self.source_offset()
        end = pos + len(self.get_starttag_text())
        if tag in ("head", "html"):
            self.head = end
        if tag == "style":
            self.in_style = True
        if tag == "meta" and (a.get("name") or "").lower() == "viewport":
            self.viewport = True
            content = a.get("content") or "width=device-width, initial-scale=1"
            content = re.sub(
                r"viewport-fit\s*=\s*[^,; ]+",
                "viewport-fit=cover",
                content,
                flags=re.IGNORECASE,
            )
            if "viewport-fit=cover" not in content:
                content += ", viewport-fit=cover"
            a["content"] = content
            self.edits.append((pos, end, "<meta" + attrs_html(a) + ">"))
        elif tag == "link" and "stylesheet" in (a.get("rel") or "").lower().split():
            f = asset(a.get("href", ""))
            css = css_urls(f.read_text("utf-8-sig"), f.parent)
            css = re.sub(
                r"</style", lambda m: "<\\/" + m[0][2:], css, flags=re.IGNORECASE
            )
            media = attrs_html({"media": a["media"]}) if "media" in a else ""
            self.edits.append((pos, end, f"<style{media}>\n{css}\n</style>"))
        elif tag == "script" and "src" in a:
            ref = a.pop("src")
            if re.fullmatch(r"(?:\./)?_lesson\.js(?:[?#].*)?", ref, re.IGNORECASE):
                replacement = "" if self.connected else self.bridge
                self.connected = True
            else:
                code = asset(ref).read_text("utf-8-sig")
                code = re.sub(
                    r"</script", lambda m: "<\\/" + m[0][2:], code, flags=re.IGNORECASE
                )
                replacement = "<script" + attrs_html(a) + ">\n" + code + "\n</script>"
            self.script = pos, replacement
        elif tag in ("img", "audio", "video", "track", "source", "input", "image"):
            changed = False
            for k in ("src", "poster", "href", "xlink:href"):
                if a.get(k):
                    a[k] = inline_url(a[k])
                    changed = True
            if changed:
                self.edits.append(
                    (
                        pos,
                        end,
                        "<"
                        + tag
                        + attrs_html(a)
                        + ("/>" if self.get_starttag_text().endswith("/>") else ">"),
                    )
                )

    def handle_data(self, text):
        if self.in_style:
            pos = self.source_offset()
            self.edits.append((pos, pos + len(text), css_urls(text, site)))

    def handle_endtag(self, tag):
        if tag == "script" and self.script:
            pos, replacement = self.script
            self.edits.append(
                (pos, self.source.index(">", self.source_offset()) + 1, replacement)
            )
            self.script = None
        elif tag == "body":
            self.body_end = self.source_offset()
        elif tag == "style":
            self.in_style = False

    def build(self):
        self.feed(self.source)
        self.close()
        if self.script:
            sys.exit("Unclosed script tag")
        if not re.search(r"<meta\s+charset\s*=", self.source, re.IGNORECASE):
            self.edits.append((self.head, self.head, '<meta charset="utf-8">'))
        if not self.viewport:
            self.edits.append(
                (
                    self.head,
                    self.head,
                    '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">',
                )
            )
        if not self.connected:
            self.edits.append((self.body_end, self.body_end, self.bridge))
        result = self.source
        for start, end, value in sorted(self.edits, reverse=True):
            result = result[:start] + value + result[end:]
        return result


def bundle_html():
    source = asset("index.html").read_text("utf-8-sig")
    bridge = Path(__file__).with_name("bridge.js").read_text("utf8")
    state_file = data / "state.json"
    initial = {
        "mode": "artifact",
        "lessonId": "/".join(base.parts[-2:]),
        "rev": str(state_file.stat().st_mtime_ns) if state_file.exists() else "0",
        "state": current(),
        "pending": pending(),
        "answers": [read(p) for p in sorted(data.glob("a-*.json"))],
    }
    payload = json.dumps(initial, ensure_ascii=True).replace("<", r"\u003c")
    bridge = re.sub(
        r"</script", lambda m: "<\\/" + m[0][2:], bridge, flags=re.IGNORECASE
    )
    tags = f"<script>window.__LESSON_INITIAL_DATA__={payload};</script>\n<script>\n{bridge}\n</script>"
    return BundleParser(source, tags).build()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, value, mime="application/json"):
        if not isinstance(value, bytes):
            value = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(value)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(value)

    def route(self):
        path = urlsplit(self.path).path
        if self.headers.get("Host") != host or not path.startswith(prefix):
            return None
        return unquote(path[len(prefix) :])

    def do_GET(self):
        name = self.route()
        if name is None:
            return self.send_error(404)
        if name == "_status":
            with lock:
                return self.send(
                    {
                        "state": current(),
                        "pending": pending(),
                        "answers": [read(p) for p in sorted(data.glob("a-*.json"))],
                    }
                )
        if name == "_lesson.js":
            return self.send(
                Path(__file__).with_name("bridge.js").read_bytes(),
                "text/javascript; charset=utf-8",
            )
        f = (site / (name or "index.html")).resolve()
        if not f.is_relative_to(site) or not f.is_file() or ":" in name:
            return self.send_error(404)
        self.send(
            f.read_bytes(),
            mimetypes.guess_type(f.name)[0] or "application/octet-stream",
        )

    def do_POST(self):
        action = self.route()
        if (
            action not in ("_save", "_ask")
            or self.headers.get("Origin") != "http://" + host
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.send_error(403)
        try:
            n = int(self.headers["Content-Length"])
            if not 0 < n <= 524288:
                return self.send_error(413)
            body = json.loads(self.rfile.read(n).decode("utf8"))
            if not isinstance(body, dict) or not isinstance(body.get("state"), dict):
                return self.send_error(400)
            if action == "_ask" and not isinstance(body.get("question"), str):
                return self.send_error(400)
        except (ValueError, TypeError):
            return self.send_error(400)
        with lock:
            if action == "_ask" and pending():
                return self.send_error(409)
            put(data / "state.json", body["state"])
            if action == "_ask":
                key = str(time.time_ns())
                put(
                    data / f"q-{key}.json",
                    {"id": key, "question": body["question"], "state": body["state"]},
                )
                return self.send({"id": key})
            self.send({"ok": True})


if cmd == "init":
    site.mkdir(parents=True, exist_ok=True)
    data.mkdir(exist_ok=True)
    print(site)
elif not data.is_dir():
    sys.exit("Run init first")
elif cmd == "serve":
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    host = "127.0.0.1:" + str(server.server_port)
    prefix = "/" + secrets.token_urlsafe(24) + "/"
    print("http://" + host + prefix, flush=True)
    server.serve_forever()
elif cmd in ("wait", "status"):
    end = time.monotonic() + (float(args[0] if args else 90) if cmd == "wait" else 0)
    while not (q := pending()) and time.monotonic() < end:
        time.sleep(0.4)
    output({"pending": q, "state": current() if cmd == "status" else None})
elif cmd == "reply":
    if len(args) not in (2, 3) or not re.fullmatch(r"[0-9]+", args[0]):
        sys.exit("Expected a numeric event ID and a feedback file")
    key = args[0]
    q = read(data / f"q-{key}.json")
    if not q or q.get("id") != key or (data / f"a-{key}.json").exists():
        sys.exit("No matching pending question")
    put(
        data / f"a-{key}.json",
        {
            "id": key,
            "question": q["question"],
            "text": Path(args[1]).read_text("utf-8-sig"),
            "reload": args[2:] == ["reload"],
        },
    )
    print("Saved")
elif cmd == "sync":
    if len(args) != 1:
        sys.exit(USAGE)
    raw = sys.stdin.buffer.read() if args[0] == "-" else Path(args[0]).read_bytes()
    try:
        question, state = parse_sync_payload(raw.decode("utf-8-sig").strip())
    except (ValueError, RecursionError) as err:
        sys.exit(f"Invalid submission: {err}")
    if state is not None:
        put(data / "state.json", state)
    key = None
    if question:
        key = str(time.time_ns())
        put(
            data / f"q-{key}.json",
            {"id": key, "question": question, "state": current()},
        )
    output({"id": key, "saved": True, "state_updated": state is not None})
elif cmd == "bundle":
    result = bundle_html()
    if not args:
        print(result)
    else:
        out = Path(args[0]).resolve()
        if (
            out.is_relative_to(site)
            or out.is_relative_to(data)
            or out.suffix.lower() not in (".htm", ".html")
        ):
            sys.exit("Write HTML outside page/ and record/")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(result, encoding="utf8")
        print(out)
else:
    sys.exit(USAGE)
