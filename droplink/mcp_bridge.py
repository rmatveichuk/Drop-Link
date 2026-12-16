"""Stdio MCP bridge; talks only to the running app's current-user local pipe."""
import hashlib
import json
import os
import sys
from pathlib import Path
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtNetwork import QLocalSocket
from .mcp_protocol import Protocol, MAX_MESSAGE


def server_name(config_path):
    identity = os.path.normcase(os.path.realpath(config_path)).encode('utf-8')
    return 'DropLinkMCP-' + hashlib.sha256(identity).hexdigest()[:24]


def call_app(config_path, name, arguments):
    sock = QLocalSocket()
    sock.connectToServer(server_name(config_path))
    if not sock.waitForConnected(1500):
        raise RuntimeError('Drop Link с MCP не запущен для этого config.json. Откройте соответствующую сборку.')
    try:
        sock.write((json.dumps({'tool': name, 'arguments': arguments}, ensure_ascii=False) + '\n').encode('utf-8'))
        sock.flush()
        if not sock.canReadLine() and not sock.waitForReadyRead(5000):
            raise RuntimeError('Приложение не ответило. Запись не повторяется автоматически; проверьте состояние.')
        data = bytearray()
        while not data.endswith(b'\n'):
            data.extend(bytes(sock.readAll()))
            if len(data) > 2 * 1024 * 1024:
                raise RuntimeError('Response too large')
            if not data.endswith(b'\n') and not sock.waitForReadyRead(5000):
                raise RuntimeError('Incomplete response')
        response = json.loads(data)
        if 'error' in response:
            raise RuntimeError(response['error'])
        return response['result']
    finally:
        sock.abort()


def main(config_path=None):
    app = QCoreApplication.instance() or QCoreApplication([])
    config_path = config_path or Path(__file__).resolve().parents[1] / 'config.json'
    protocol = Protocol(lambda name, args: call_app(config_path, name, args))
    sys.stdin.reconfigure(encoding='utf-8')
    sys.stdout.reconfigure(encoding='utf-8')
    while True:
        line = sys.stdin.buffer.readline(MAX_MESSAGE + 1)
        if not line:
            break
        if len(line) > MAX_MESSAGE:
            break
        try:
            response = protocol.handle(json.loads(line))
        except (ValueError, UnicodeError):
            response = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}}
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)
    return 0


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else None)
