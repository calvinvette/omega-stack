"""Exercise AskΩ against real, disposable HTTP agent and MCP endpoints."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
from threading import Thread
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from deploy.tools import ask, identity


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, body, *, headers=None, sse=False):
        raw = json.dumps(body).encode()
        if sse:
            raw = b': ping\n\nevent: message\ndata: ' + raw + b'\n\n'
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream' if sse else 'application/json')
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(raw)

    def do_DELETE(self):
        self.server.closed.append((self.path, self.headers.get('MCP-Session-Id')))
        self.send_response(204)
        self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append((self.path, body, self.headers.get('Authorization')))
        if self.path == '/graphrag':
            return self.respond(self.server.answer)
        if self.path == '/v1/chat/completions':
            if body['messages'][-1]['role'] == 'tool':
                values = [m['content'] for m in body['messages'] if m['role'] == 'tool']
                message = {'role': 'assistant', 'content': '\n'.join(values)}
            else:
                calls = [{'id': f'c{i}', 'type': 'function', 'function': {
                    'name': t['function']['name'], 'arguments': '{"query":"review"}'}}
                    for i, t in enumerate(body.get('tools', []))]
                if self.server.forge:
                    calls[0]['function']['name'] = 'admin__write'
                message = {'role': 'assistant', 'content': None, 'tool_calls': calls}
            return self.respond({'choices': [{'message': message}]})
        session = 's-' + self.path[1:]
        method = body['method']
        if method != 'initialize' and (self.headers.get('MCP-Session-Id') != session or
                                       self.headers.get('MCP-Protocol-Version') != '2025-11-25'):
            return self.send_error(400)
        if method == 'notifications/initialized':
            self.send_response(202)
            self.end_headers()
            return
        headers = {}
        if method == 'initialize':
            result = {'protocolVersion': '2025-11-25', 'capabilities': {'tools': {}},
                      'serverInfo': {'name': 'test', 'version': '1'}}
            headers['MCP-Session-Id'] = session
        elif method == 'tools/list':
            result = {'tools': [{'name': name, 'description': 'Synthetic tool', 'inputSchema': {'type': 'object'}}
                                for name in ('search', 'write')]}
        elif method == 'tools/call' and body['params'] == {'name': 'search', 'arguments': {'query': 'review'}}:
            result = {'content': [{'type': 'text', 'text': 'source-' + self.path[1:]}]}
        else:
            return self.send_error(400)
        self.respond({'jsonrpc': '2.0', 'id': body['id'], 'result': result}, headers=headers,
                     sse=self.path == '/two' and method == 'tools/call')


class AgentTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name, 'gateway.db')
        self.file = Path(folder.name, 'ask.json')
        token = Path(folder.name, 'agent-token')
        token.write_text('agent-only-key')
        self.server = server = ThreadingHTTPServer(('127.0.0.1', 0), Endpoint)
        server.calls, server.closed, server.forge = [], [], False
        server.answer = {'answer': '**Confirmed** [^intake]', 'citations': [
            {'id': 'intake', 'documentId': 'M01', 'locator': 'p. 1', 'quote': 'Intake confirmed'}]}
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever, args=(.01,), daemon=True).start()
        self.addCleanup(server.shutdown)
        origin = f'http://127.0.0.1:{server.server_port}'
        self.config = {
            'documents': [{'id': 'manual', 'name': 'Manual.md', 'text': 'Use the morning review.'}],
            'servers': [{'id': s, 'name': 'Source ' + s, 'url': origin + '/' + s, 'tools': ['search']}
                        for s in ('one', 'two')],
            'agents': [
                {'id': 'graph', 'name': 'Graph', 'type': 'graphrag', 'defaultDocuments': ['manual'],
                 'url': origin + '/graphrag', 'systemPrompt': 'Cite sources.', 'allowAddendum': True,
                 'tokenFile': str(token)},
                {'id': 'model', 'name': 'Model', 'type': 'openai', 'model': 'omega-local',
                 'url': origin + '/v1/chat/completions', 'systemPrompt': 'Consult the index.',
                 'tokenFile': str(token), 'servers': ['one', 'two'], 'defaultServers': ['one']},
            ],
        }
        self.file.write_text(json.dumps(self.config))
        env = patch.dict(os.environ, HOSTUI_ASK_CONFIG=str(self.file))
        env.start()
        self.addCleanup(env.stop)
        self.user = identity.Actor('https://issuer.test', str(uuid4()), 'operator', int(time.time()) + 120)
        self.turn = {'agent': 'graph', 'question': 'What was confirmed?', 'selection': ['M01']}

    def call(self, suffix='', data=None, recheck=None):
        return ask.handle(self.db, self.user, 'GET' if data is None else 'POST',
                          ask.BASE + suffix, data, recheck or (lambda: self.user))

    def test_graphrag_combines_static_personal_and_live_documents_with_private_prompts(self):
        status, catalog = self.call()
        self.assertEqual(status, 200)
        for secret in ('Cite sources.', 'agent-only-key', '127.0.0.1', 'Use the morning review.'):
            self.assertNotIn(secret, json.dumps(catalog))
        options = {'documents': ['M02'], 'addendum': 'Include dates.'}
        self.assertEqual(self.call('/preferences', {'agent': 'graph', 'options': options})[0], 200)
        code, thread = self.call('/turns', {**self.turn, 'options': {'addendum': 'In French.'}})
        self.assertEqual(code, 200)
        _, body, key = self.server.calls[-1]
        self.assertEqual(key, 'Bearer agent-only-key')
        self.assertEqual(body['systemPrompt'], 'Cite sources.')
        self.assertEqual(body['addendum'], 'In French.')
        self.assertEqual([d['id'] for d in body['documents']], ['manual', 'M02', 'M01'])
        self.assertEqual(thread['turns'][0]['citations'][0]['name'], 'Intake confirmation.eml')
        self.assertEqual(thread['turns'][0]['citations'][0]['locator'], 'p. 1')
        self.assertEqual(self.call('/turns', {**self.turn, 'thread': thread['id'], 'revision': 1})[0], 200)
        second = self.server.calls[-1][1]
        self.assertEqual(second['history'][0]['answer'], '**Confirmed** [^intake]')
        self.assertEqual(second['addendum'], 'Include dates.')
        self.assertNotIn('In French.', json.dumps(self.call('/threads/' + thread['id'])))

    def test_only_selected_servers_and_allowlisted_tools_receive_requests(self):
        turn = {**self.turn, 'agent': 'model', 'options': {'servers': ['one', 'two']}}
        status, thread = self.call('/turns', turn)
        self.assertEqual(status, 200)
        answer = thread['turns'][0]['answer']
        self.assertIn('source-one', answer)
        self.assertIn('source-two', answer)
        self.assertCountEqual(self.server.closed, [('/one', 's-one'), ('/two', 's-two')])
        models = [b for path, b, _ in self.server.calls if path.startswith('/v1/')]
        self.assertEqual(len(models[0]['tools']), 2)
        self.assertEqual(models[0]['messages'][0]['content'], 'Consult the index.')
        self.assertTrue(all(auth is None for path, _, auth in self.server.calls if not path.startswith('/v1/')))
        self.server.calls.clear()
        self.assertEqual(self.call('/turns', {**turn, 'options': {'servers': ['two']}})[0], 200)
        self.assertNotIn('/one', [p for p, _, _ in self.server.calls])
        self.assertEqual(self.call('/turns', {**turn, 'options': {'addendum': 'alter'}})[0], 403)
        self.server.forge = True
        self.assertEqual(self.call('/turns', turn)[0], 502)

    def test_bad_citations_and_revocation_leave_no_chat_history(self):
        self.assertEqual(self.call('/turns', self.turn, lambda: None)[0], 403)
        self.server.answer['citations'][0]['documentId'] = 'M06'
        self.assertEqual(self.call('/turns', self.turn)[0], 502)
        self.assertEqual(self.call('/threads')[1]['items'], [])
        self.config['agents'][0]['url'] = 'http://model.example/v1'
        self.file.write_text(json.dumps(self.config))
        self.assertEqual(self.call('/turns', self.turn)[0], 403)
