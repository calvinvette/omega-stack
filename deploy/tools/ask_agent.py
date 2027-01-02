"""Bounded, server-only HTTP adapters for AskΩ. Never forward browser credentials."""
from contextlib import ExitStack
from http.client import HTTPConnection, HTTPSConnection, HTTPException
import json
from pathlib import Path
import re
from time import monotonic
from urllib.parse import urlsplit

if __package__:
    from .ask_policy import Rejected, require, text
else:
    from ask_policy import Rejected, require, text


MAX_RESPONSE = 1_048_576


def events(response, rpc_id, deadline):
    """Read one matching response, ignoring keepalives and unrelated MCP notifications."""
    budget, fields = MAX_RESPONSE, []
    while budget > 0 and monotonic() < deadline:
        line = response.readline(budget + 1)
        require(line and len(line) <= budget, 502)
        budget -= len(line)
        if line.startswith(b'data:'):
            fields.append(line[5:].lstrip())
        elif not line.strip() and fields:
            message = json.loads(b'\n'.join(fields))
            if isinstance(message, dict) and message.get('id') == rpc_id:
                return message
            fields.clear()
    raise Rejected(502)


def exchange(endpoint, body, deadline, headers=None, method='POST'):
    parts = urlsplit(endpoint['url'])
    remaining = deadline - monotonic()
    require(remaining > 0, 502)
    transport = HTTPSConnection if parts.scheme == 'https' else HTTPConnection
    conn = transport(parts.hostname, parts.port, timeout=min(remaining, 45))
    request_headers = {'Content-Type': 'application/json', 'Accept': 'application/json', **(headers or {})}
    if 'tokenFile' in endpoint:
        token = text(Path(endpoint['tokenFile']).read_text(encoding='utf-8'), 8192)
        require(not any(c.isspace() for c in token), 502)
        request_headers['Authorization'] = 'Bearer ' + token
    payload = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    require(not payload or len(payload) <= 2_000_000, 502)
    try:
        path = (parts.path or '/') + ('?' + parts.query if parts.query else '')
        conn.request(method, path, payload, request_headers)
        with conn.getresponse() as response:
            if method == 'DELETE' or (response.status == 202 and body.get('method') == 'notifications/initialized'):
                return {}, None
            require(response.status == 200, 502)
            kind = response.headers.get_content_type()
            if kind == 'text/event-stream' and body.get('jsonrpc') == '2.0':
                result = events(response, body['id'], deadline)
            else:
                require(kind == 'application/json', 502)
                raw = response.read(MAX_RESPONSE + 1)
                require(len(raw) <= MAX_RESPONSE, 502)
                result = json.loads(raw)
            require(isinstance(result, dict), 502)
            return result, response.headers.get('MCP-Session-Id')
    finally:
        conn.close()


def cited_answer(message, docs):
    answer = text(message.get('answer', message.get('content')), 48000)
    citations = message.get('citations', [])
    require(isinstance(citations, list) and len(citations) <= 100, 502)
    names = {d['id']: d['name'] for d in docs}
    result, seen = [], set()
    for index, source in enumerate(citations, 1):
        require(isinstance(source, dict), 502)
        key = source.get('documentId')
        label = str(source.get('id', index))
        require(key in names and re.fullmatch('[a-zA-Z0-9_-]{1,64}', label) and label not in seen, 502)
        seen.add(label)
        item = {'id': label, 'documentId': key, 'name': names[key]}
        for field, limit in (('locator', 180), ('quote', 1200)):
            if source.get(field):
                item[field] = text(source[field], limit)
        result.append(item)
    return answer, result


def messages(prompt, addendum, history, question, documents):
    result = [{'role': 'system', 'content': prompt}]
    if addendum:
        result.append({'role': 'user', 'content': 'Additional user preferences:\n' + addendum})
    for t in history:
        result.extend([{'role': 'user', 'content': t['question']}, {'role': 'assistant', 'content': t['answer']}])
    content = {'question': question, 'documents': documents}
    result.append({'role': 'user', 'content': json.dumps(content, ensure_ascii=False)})
    return result


class MCP:
    """One short-lived Streamable HTTP session per approved server and user turn."""
    def __init__(self, server, deadline):
        self.server, self.deadline = server, deadline
        self.headers = {'Accept': 'application/json, text/event-stream'}
        self.sequence = 0

    def rpc(self, method, params, notification=False):
        self.sequence += 1
        data = {'jsonrpc': '2.0', 'method': method, 'params': params}
        if not notification:
            data['id'] = self.sequence
        reply, sid = exchange(self.server, data, self.deadline, self.headers)
        if notification:
            return
        require(reply.get('jsonrpc') == '2.0' and reply.get('id') == self.sequence
                and 'error' not in reply and isinstance(reply.get('result'), dict), 502)
        if method == 'initialize' and sid is not None:
            require(re.fullmatch('[!-~]{1,256}', sid), 502)
            self.headers['MCP-Session-Id'] = sid
        return reply['result']

    def discover(self):
        hello = self.rpc('initialize', {'protocolVersion': '2025-11-25', 'capabilities': {},
                                        'clientInfo': {'name': 'omega-hostui', 'version': '1'}})
        version = hello.get('protocolVersion')
        require(version in ('2025-11-25', '2025-06-18', '2025-03-26') and 'tools' in hello['capabilities'], 502)
        self.headers['MCP-Protocol-Version'] = version
        self.rpc('notifications/initialized', {}, notification=True)
        params, pending = {}, set(self.server['tools'])
        for _ in range(8):
            listing = self.rpc('tools/list', params)
            for tool in listing['tools']:
                if tool['name'] in pending:
                    pending.remove(tool['name'])
                    require(isinstance(tool['inputSchema'], dict), 502)
                    yield tool
            if not pending or not listing.get('nextCursor'):
                break
            params = {'cursor': text(listing['nextCursor'], 2048)}
        require(not pending, 502)

    def close(self):
        if 'MCP-Session-Id' in self.headers:
            try:
                exchange(self.server, None, min(self.deadline, monotonic() + 2), self.headers, 'DELETE')
            except (OSError, HTTPException, Rejected, ValueError):
                pass  # A server may not implement session termination.


def tool_catalog(servers, stack, deadline):
    bindings, catalog = {}, []
    for i, server in enumerate(servers):
        client = MCP(server, deadline)
        stack.callback(client.close)
        for j, tool in enumerate(client.discover()):
            # Distinct names even when servers export the same function.
            alias = f'm{i}_{j}_' + re.sub('[^a-zA-Z0-9_-]', '_', tool['name'])[:54]
            bindings[alias] = (client, tool['name'])
            desc = server['name'] + ' — ' + str(tool.get('description', ''))[:1000]
            catalog.append({'type': 'function', 'function': {'name': alias, 'description': desc,
                                                               'parameters': tool['inputSchema']}})
    return catalog, bindings


def execute_tools(calls, bindings, seen):
    require(isinstance(calls, list) and 0 < len(calls) <= 8 - len(seen), 502)
    requests = []
    for call in calls:
        call_id = text(call['id'], 128)
        name = call['function']['name']
        require(call.get('type') == 'function' and call_id not in seen and name in bindings, 502)
        seen.add(call_id)
        arguments = json.loads(text(call['function']['arguments'], 16000))
        require(isinstance(arguments, dict), 502)
        client, tool = bindings[name]
        requests.append((call_id, client, {'name': tool, 'arguments': arguments}))
    results = []
    for call_id, client, params in requests:
        result = client.rpc('tools/call', params)
        require(not result.get('isError'), 502)
        # Send only text or structured data, never follow returned resource links.
        content = result.get('structuredContent')
        if content is None:
            content = [c['text'] for c in result['content'] if c.get('type') == 'text']
        value = json.dumps(content, ensure_ascii=False)
        require(len(value) <= 32000, 502)
        results.append({'role': 'tool', 'tool_call_id': call_id, 'content': value})
    return results


def complete(agent, question, previous, docs, addendum, servers):
    history = [{k: t[k] for k in ('question', 'answer', 'documents')} for t in previous]
    try:
        deadline = monotonic() + 60
        graph = agent['type'] == 'graphrag'
        if graph:
            request = {'systemPrompt': agent['systemPrompt'], 'addendum': addendum, 'question': question,
                       'history': history, 'documents': docs, 'toolMessages': []}
        else:
            request = {'model': agent['model'], 'stream': False,
                       'messages': messages(agent['systemPrompt'], addendum, history, question, docs)}
        with ExitStack() as stack:
            tools, bindings = tool_catalog(servers, stack, deadline)
            if tools:
                request['tools'] = tools
            seen = set()
            for step in range(4):
                reply, _ = exchange(agent, request, deadline)
                message = reply if graph else reply['choices'][0]['message']
                require(isinstance(message, dict), 502)
                calls = message.get('tool_calls')
                if not calls:
                    return cited_answer(message, docs)
                require(step < 3, 502)
                results = execute_tools(calls, bindings, seen)
                stream = request['toolMessages' if graph else 'messages']
                stream.append({'role': 'assistant', 'content': None, 'tool_calls': calls})
                stream.extend(results)
    except (Rejected, OSError, ValueError, TypeError, KeyError, HTTPException, RecursionError,
            AttributeError, OverflowError, IndexError) as exc:
        # The response, URL, credentials, prompts and raw tool diagnostics must not reach logs or clients.
        raise Rejected(502) from exc
