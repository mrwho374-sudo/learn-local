"""Local lesson transport. Python 3.10+, no external services."""
import json, os, secrets, sys, time, mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, unquote
from threading import Lock

if len(sys.argv) < 3:
    sys.exit('lesson.py init|serve|status|wait|reply COURSE_DIR [seconds | eventID textFile [reload]]')
cmd, folder, *args = sys.argv[1:]
base = Path(folder).resolve()
site = base / 'page'
data = base / 'record'
lock = Lock()
sys.stdout.reconfigure(encoding='utf-8')

def put(path, obj):
    tmp = path.with_suffix('.tmp-' + secrets.token_hex(5))
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf8')
    tmp.replace(path)

def read(path, default=None):
    return json.loads(path.read_text('utf8')) if path.exists() else default

def pending():
    for p in sorted(data.glob('q-*.json')):
        if not (data / ('a-' + p.name[2:])).exists():
            return read(p)
    return None

def current():
    return read(data/'state.json', {})

def output(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass

    def send(self, value, mime='application/json'):
        if not isinstance(value, bytes):
            value = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(value)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(value)

    def route(self):
        path = urlsplit(self.path).path
        if self.headers.get('Host') != host or not path.startswith(prefix):
            return None
        return unquote(path[len(prefix):])

    def do_GET(self):
        name = self.route()
        if name is None:
            return self.send_error(404)
        if name == '_status':
            with lock:
                return self.send({'state':current(),'pending':pending(),
                    'answers':[read(p) for p in sorted(data.glob('a-*.json'))]})
        if name == '_lesson.js':
            return self.send(Path(__file__).with_name('bridge.js').read_bytes(),'text/javascript; charset=utf-8')
        f = (site / (name or 'index.html')).resolve()
        if not f.is_relative_to(site) or not f.is_file() or ':' in name:
            return self.send_error(404)
        self.send(f.read_bytes(),mimetypes.guess_type(f.name)[0] or 'application/octet-stream')

    def do_POST(self):
        action = self.route()
        if action not in ('_save','_ask') or self.headers.get('Origin') != 'http://'+host or self.headers.get('Content-Type') != 'application/json':
            return self.send_error(403)
        try:
            n = int(self.headers['Content-Length'])
            if not 0 < n <= 524288:
                return self.send_error(413)
            body = json.loads(self.rfile.read(n).decode('utf8'))
            if not isinstance(body,dict) or not isinstance(body.get('state'),dict):
                return self.send_error(400)
            if action == '_ask' and not isinstance(body.get('question'),str):
                return self.send_error(400)
        except (ValueError,TypeError):
            return self.send_error(400)
        with lock:
            if action == '_ask' and pending():
                return self.send_error(409)
            put(data/'state.json',body['state'])
            if action == '_ask':
                key = str(time.time_ns())
                put(data/f'q-{key}.json',dict(id=key,question=body['question'],state=body['state']))
                return self.send({'id':key})
            self.send({'ok':True})

if cmd == 'init':
    site.mkdir(parents=True,exist_ok=True)
    data.mkdir(exist_ok=True)
    print(site)
elif not data.is_dir():
    sys.exit('Run init first')
elif cmd == 'serve':
    server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
    host = '127.0.0.1:'+str(server.server_port)
    prefix = '/'+secrets.token_urlsafe(24)+'/'
    print('http://'+host+prefix,flush=True)
    server.serve_forever()
elif cmd in ('wait','status'):
    end = time.monotonic() + (float(args[0] if args else 90) if cmd=='wait' else 0)
    while not (q:=pending()) and time.monotonic()<end:
        time.sleep(.4)
    output({'pending':q,'state':current() if cmd=='status' else None})
elif cmd == 'reply':
    q = pending()
    if not q or args[0]!=q['id']:
        sys.exit('No matching pending question')
    put(data/f"a-{q['id']}.json",dict(id=q['id'],question=q['question'],
        text=Path(args[1]).read_text('utf-8-sig'),reload=args[2:]==['reload']))
    print('Saved')
else:
    sys.exit('Unknown command')