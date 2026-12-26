"""Share the active loopback dashboard address with the desktop process."""
import os
from pathlib import Path
from urllib.parse import quote, urlsplit

ADDRESS_FILE = Path(__file__).resolve().parents[2] / 'logs' / 'agent' / 'workspace-url.txt'


def local_url(value):
    try:
        parsed = urlsplit(value)
        if (parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost', '::1')
                and parsed.port and not parsed.username and not parsed.password
                and parsed.path in ('', '/') and not parsed.query and not parsed.fragment):
            return value.rstrip('/')
    except ValueError:
        pass
    return None


def register_workspace(server):
    """Use the ASGI socket address, never the client-supplied Host header."""
    if not server or server[0] not in ('127.0.0.1', '::1'):
        return
    host = '[::1]' if server[0] == '::1' else server[0]
    address = local_url(f'http://{host}:{server[1]}')
    if not address:
        return
    try:
        if ADDRESS_FILE.exists() and ADDRESS_FILE.read_text(encoding='utf-8') == address:
            return
        ADDRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = ADDRESS_FILE.with_suffix(f'.{os.getpid()}.tmp')
        temporary.write_text(address, encoding='utf-8')
        temporary.replace(ADDRESS_FILE)
    except OSError:
        pass  # Notifications remain usable with the configured/default address.


def task_url(task_id):
    address = local_url(os.environ.get('AGENT_WORKSPACE_URL', ''))
    if not address:
        try:
            address = local_url(ADDRESS_FILE.read_text(encoding='utf-8'))
        except OSError:
            pass
    return (address or 'http://127.0.0.1:8000') + '/agent?task=' + quote(task_id, safe='')
