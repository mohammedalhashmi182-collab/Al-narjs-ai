import hashlib, hmac, json, os, subprocess, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, unquote

STATE = {"ready": False, "error": None, "size": 0, "sha256": None, "tables": 0, "entries": 0}
TOKEN = os.environ.get("BACKUP_TOKEN", "")

def run_dump():
    try:
        url = urlparse(os.environ["DATABASE_URL"])
        env = dict(os.environ)
        env["PGHOST"] = url.hostname or ""
        env["PGPORT"] = str(url.port or 5432)
        env["PGUSER"] = unquote(url.username or "")
        env["PGPASSWORD"] = unquote(url.password or "")
        env["PGDATABASE"] = (url.path or "/").lstrip("/")
        env["PGSSLMODE"] = "prefer"
        r = subprocess.run(["pg_dump", "--format=custom", "--no-owner", "--no-privileges",
                            "-f", "/tmp/backup.dump"],
                           env=env, capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            STATE["error"] = "pg_dump failed rc=%d" % r.returncode
            return
        lst = subprocess.run(["pg_restore", "--list", "/tmp/backup.dump"],
                             capture_output=True, text=True, timeout=300)
        lines = [l for l in lst.stdout.splitlines() if l and not l.startswith(";")]
        STATE["entries"] = len(lines)
        STATE["tables"] = sum(1 for l in lines if " TABLE " in l and "TABLE DATA" not in l)
        h = hashlib.sha256()
        with open("/tmp/backup.dump", "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        STATE["size"] = os.path.getsize("/tmp/backup.dump")
        STATE["sha256"] = h.hexdigest()
        STATE["ready"] = True
    except Exception as e:
        STATE["error"] = type(e).__name__

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"ready": STATE["ready"], "error": STATE["error"]})
            return
        if not TOKEN or not hmac.compare_digest(self.headers.get("X-Token", ""), TOKEN):
            self._json(403, {"error": "forbidden"})
            return
        if self.path == "/meta":
            self._json(200, STATE)
            return
        if self.path == "/backup" and STATE["ready"]:
            size = os.path.getsize("/tmp/backup.dump")
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with open("/tmp/backup.dump", "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    self.wfile.write(chunk)
            return
        self._json(404, {"error": "not found"})

threading.Thread(target=run_dump, daemon=True).start()
HTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), H).serve_forever()
