"""Optional OIDC authorization for the Stack gateway. No tokens or emails are persisted."""
from base64 import b64encode
from dataclasses import dataclass
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
from threading import Lock
import time
from urllib.parse import urlencode, urlsplit
from uuid import UUID


@dataclass(frozen=True)
class Actor:
    issuer: str
    subject: str
    role: str
    expires: int


def role_of(actor):
    return actor.role if isinstance(actor, Actor) else actor


def owner(actor):
    return actor.issuer + '#' + actor.subject if isinstance(actor, Actor) else actor


DEFAULT_FILE = Path('/var/lib/omega-hostui/identity.json')


def requires_oidc():
    # An invalid file or unavailable explicit path must not restore shared browser credentials.
    if 'HOSTUI_OIDC_FILE' in os.environ:
        return True
    try:
        DEFAULT_FILE.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def settings():
    path = Path(os.environ.get('HOSTUI_OIDC_FILE', DEFAULT_FILE))
    try:
        if path.is_symlink() or path.stat().st_mode & 0o077:
            return None
        data = json.loads(path.read_bytes())
        if not re.fullmatch(r'[A-Za-z0-9_-]{32,}', data['secret']):
            return None
        for key, suffix in [('issuer', '/realms/omega'), ('origin', ''), ('factory', '')]:
            if not re.fullmatch(r'https://[a-z0-9.-]+(:[0-9]{1,5})?' + suffix, data[key]):
                return None
        return data
    except (OSError, ValueError, TypeError, KeyError):
        return None


def public_config():
    data = settings()
    if data:
        return {'issuer': data['issuer'], 'clientId': 'omega-hostui',
                'origin': data['origin'], 'factory': data['factory']}
    return None


def introspect(data, token):
    # Fixed configured endpoint with standard CA and hostname verification. Never follow a redirect.
    url = urlsplit(data['issuer'])
    client = HTTPSConnection(url.hostname, url.port or 443, timeout=4)
    basic = b64encode(('omega-stack:' + data['secret']).encode()).decode()
    try:
        client.request('POST', url.path + '/protocol/openid-connect/token/introspect',
                       urlencode({'token': token, 'token_type_hint': 'access_token'}),
                       {'Content-Type': 'application/x-www-form-urlencoded', 'Authorization': 'Basic ' + basic})
        response = client.getresponse()
        if response.status == 200 and response.headers.get_content_type() == 'application/json':
            return json.loads(response.read(65536))
        return None
    finally:
        client.close()


def actor_for(data, issuer, now):
    if (not isinstance(data, dict) or data.get('active') is not True or data.get('iss') != issuer
            or data.get('typ') != 'Bearer' or data.get('azp') != 'omega-hostui'
            or data.get('aud') not in ('omega-stack', ['omega-stack'])
            or data.get('email_verified') is not True or type(data.get('exp')) is not int
            or type(data.get('iat')) is not int or not data['iat'] <= now + 30
            or not max(now, data['iat']) < data['exp'] <= data['iat'] + 3600):
        return None
    subject = data.get('sub')
    try:
        if not isinstance(subject, str) or str(UUID(subject)) != subject:
            return None
    except ValueError:
        return None
    access = data.get('realm_access')
    roles = access.get('roles') if isinstance(access, dict) else None
    if isinstance(roles, list):
        for name in ('operator', 'viewer'):
            if 'stack-' + name in roles:
                return Actor(issuer, subject, name, data['exp'])
    return None


# Background issue fan-out can use a short presence window. All API requests still introspect.
_present = {}
_lock = Lock()


def present(recipient):
    with _lock:
        return _present.get(recipient, 0) > time.time()


def authenticate(header):
    if len(header) > 16384 or not re.fullmatch(r'Bearer [\w-]+\.[\w-]+\.[\w-]+', header, re.ASCII):
        return None
    cfg = settings()
    if not cfg:
        return None
    try:
        actor = actor_for(introspect(cfg, header[7:]), cfg['issuer'], time.time())
    except (OSError, ValueError, TypeError, HTTPException, RecursionError):
        return None
    if actor:
        with _lock:
            now = time.time()
            for key in [k for k, expiry in _present.items() if expiry <= now]:
                del _present[key]
            if actor.role == 'operator':
                _present[owner(actor)] = min(actor.expires, now + 15)
            else:
                _present.pop(owner(actor), None)
    return actor
