"""Private loopback transport for the Office command routes."""
import json
import secrets
import ssl
import urllib.request

_info = None


def running_server():
    return _info


def install_game_backend(app, port):
    from .command_center.http_api import command_router
    from .paths import ensure_data
    from .settings import Settings
    from .providers import Providers
    from .readiness import load_voice_store

    global _info
    ensure_data()
    token = secrets.token_hex(32)
    _info = dict(port=port, token=token)
    settings = Settings()
    app.state.providers = Providers(settings)
    app.state.voice_store = load_voice_store(settings)

    def authorized(request):
        header = request.headers.get('authorization', '')
        return header.isascii() and secrets.compare_digest(header, 'Bearer ' + token)

    routes = command_router(authorized)
    allowed = {
        '/api/command/state', '/api/command/barracks', '/api/command/catch-up',
        '/api/command/chat/{soldier_id}', '/ws/command/chat/{soldier_id}',
        '/api/command/soldiers/enroll', '/api/command/inbox/{item_id}/resolve',
        '/api/command/soldiers/{soldier_id}/dispatch',
        '/api/command/soldiers/{soldier_id}/permission',
        '/api/command/soldiers/{soldier_id}/stop',
    }
    routes.routes[:] = [route for route in routes.routes if route.path in allowed]
    if {route.path for route in routes.routes} != allowed:
        raise RuntimeError('Missing Office command routes')
    app.include_router(routes)


def local_request(info, path, method='GET', *, payload=None, timeout=2):
    port = info.get('port')
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError('Invalid local server port')
    scheme = info.get('scheme', 'http')
    if scheme not in ('http', 'https'):
        raise ValueError('Invalid local server scheme')
    handlers = [urllib.request.ProxyHandler({})]
    if scheme == 'https':
        try:
            context = ssl.create_default_context(cafile=info.get('tls_ca') or None)
        except OSError as error:
            raise ValueError('Cannot load the local HTTPS certificate authority; check LALO_MEETING_TLS_CA') from error
        handlers.append(urllib.request.HTTPSHandler(context=context))
    opener = urllib.request.build_opener(*handlers)
    request = urllib.request.Request(f'{scheme}://127.0.0.1:{port}' + path, method=method,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={'Authorization': 'Bearer ' + info['token'], 'Content-Type': 'application/json'})
    with opener.open(request, timeout=timeout) as response:
        return json.load(response)
