"""Minimal status page and pipeline database readiness endpoint."""
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import urlopen

UPSTREAM = os.getenv('PIPELINE_HEALTH_URL')


def ready():
    if UPSTREAM:
        with urlopen(UPSTREAM, timeout=4) as response:
            return response.status == 200
    import psycopg
    with psycopg.connect(connect_timeout=3) as conn:
        return conn.execute("SELECT PostGIS_Version(), '[1]'::vector").fetchone() is not None


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in ('/', '/health'):
            return self.send_error(404)
        try:
            ok = ready()
        except Exception as exc:
            print(type(exc).__name__, flush=True)
            ok = False
        self.send_response(200 if ok else 503)
        if self.path == '/health':
            self.send_header('Content-Type', 'application/json')
            body = b'{"status":"ok"}' if ok else b'{"status":"unavailable"}'
        else:
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            state = 'ready' if ok else 'unavailable'
            body = f'<!doctype html><title>Omega Stack</title><h1>Omega Stack</h1><p>Pipeline {state}</p>'.encode()
        self.end_headers()
        self.wfile.write(body)


if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', 3000 if UPSTREAM else 8000), Handler).serve_forever()
