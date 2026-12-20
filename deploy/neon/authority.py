"""Neon upcalls for a permanently single-owner tenant. No migration or failover."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import re


def respond(tenant, path, data):
    # The dedicated bucket has exactly one pageserver and one immutable attachment.
    if path == '/re-attach' and data.get('node_id') == 1:
        return {'tenants': [{'id': tenant, 'gen': 1, 'mode': 'AttachedSingle', 'stripe_size': 2048}]}
    if path == '/validate':
        return {'tenants': [{'id': row['id'], 'valid': row['id'] == tenant and row['gen'] == 1}
                            for row in data['tenants']]}
    raise ValueError('Unsupported request')


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.connection.settimeout(5)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 1048576:
                raise ValueError('Invalid length')
            result = respond(os.environ['TENANT'], self.path, json.loads(self.rfile.read(size)))
        except (AttributeError, KeyError, TypeError, ValueError, TimeoutError):
            self.send_error(400)
            return
        payload = json.dumps(result).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


if __name__ == '__main__':
    if not re.fullmatch('[0-9a-f]{32}', os.environ['TENANT']):
        raise SystemExit('Expected one tenant')
    HTTPServer(('0.0.0.0', 6666), Handler).serve_forever()
