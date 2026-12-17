"""Filtering forward proxy: the headless browser can only reach public addresses.

Every connection (including redirects) passes through here. We resolve the name,
check the addresses, then connect to the checked address, so DNS rebinding can't
swap it afterwards.
"""
import ipaddress
import select
import socket
import socketserver
import threading
from contextlib import contextmanager
from urllib.parse import urlsplit


def resolve(host: str, port: int, allow_local: bool) -> list[str]:
    if not allow_local and port not in (80, 443):
        raise PermissionError("port not allowed")
    addresses = [i[4][0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    if not allow_local:
        for a in addresses:
            if not ipaddress.ip_address(a.split("%")[0]).is_global:
                raise PermissionError("private address")
    # IPv4 first: many networks advertise IPv6 but can't route it.
    return sorted(dict.fromkeys(addresses), key=lambda a: ":" in a)


def connect(addresses: list[str], port: int) -> socket.socket:
    for address in addresses[:-1]:
        try:
            return socket.create_connection((address, port), timeout=5)
        except OSError:
            continue
    return socket.create_connection((addresses[-1], port), timeout=15)


def pipe(a: socket.socket, b: socket.socket) -> None:
    while True:
        ready, _, _ = select.select([a, b], [], [], 30)
        if not ready:
            return
        for src in ready:
            data = src.recv(65536)
            if not data:
                return
            (b if src is a else a).sendall(data)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = self.request.recv(4096)
                if not chunk or len(head) > 65536:
                    return
                head += chunk
            head, rest = head.split(b"\r\n\r\n", 1)
            lines = head.decode("latin-1").split("\r\n")
            method, target, version = lines[0].split(" ", 2)
            tunnel = method == "CONNECT"
            url = urlsplit("//" + target if tunnel else target)
            port = url.port or (443 if tunnel else 80)
            addresses = resolve(url.hostname, port, self.server.allow_local)
            with connect(addresses, port) as upstream:
                if tunnel:
                    self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                else:
                    path = (url.path or "/") + (f"?{url.query}" if url.query else "")
                    headers = [h for h in lines[1:]
                               if not h.lower().startswith(("connection:", "proxy-"))]
                    request = [f"{method} {path} {version}", *headers, "Connection: close"]
                    upstream.sendall("\r\n".join(request).encode("latin-1") + b"\r\n\r\n")
                if rest:
                    upstream.sendall(rest)
                pipe(self.request, upstream)
        except (PermissionError, ValueError, TypeError):
            self._reply(b"403 Forbidden")
        except OSError:
            self._reply(b"502 Bad Gateway")

    def _reply(self, status: bytes):
        try:
            self.request.sendall(b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\n\r\n")
        except OSError:
            pass


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 128  # a browser opens many connections at once
    allow_local = False


@contextmanager
def guarded_proxy(allow_local: bool = False):
    server = Server(("127.0.0.1", 0), Handler)
    server.allow_local = allow_local
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()