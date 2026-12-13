import logging
import select
import socket
import threading
from typing import Optional

logger = logging.getLogger("aelivrya")

BUFFER_SIZE = 65536


class ProxyRelay:
    """HTTP/HTTPS proxy relay — exposes upstream system proxy to hotspot clients."""

    def __init__(
        self,
        listen_host: str,
        listen_port: int,
        upstream_host: str,
        upstream_port: int,
    ):
        self.listen_host = listen_host
        self.listen_port = listen_port
        self.upstream_host = upstream_host
        self.upstream_port = upstream_port
        self._server: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self.connections_handled = 0

    @property
    def listen_address(self) -> str:
        return f"{self.listen_host}:{self.listen_port}"

    def start(self) -> None:
        if self._running:
            return
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind((self.listen_host, self.listen_port))
        self._server.listen(128)
        self._server.settimeout(1.0)
        self._running = True
        self._thread = threading.Thread(target=self._accept_loop, daemon=True, name="proxy-relay")
        self._thread.start()
        logger.info(
            "Proxy relay listening on %s -> %s:%s",
            self.listen_address,
            self.upstream_host,
            self.upstream_port,
        )

    def stop(self) -> None:
        self._running = False
        if self._server:
            try:
                self._server.close()
            except OSError:
                pass
            self._server = None
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None
        logger.info("Proxy relay stopped (%d connections handled)", self.connections_handled)

    def _accept_loop(self) -> None:
        while self._running and self._server:
            try:
                client, addr = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            logger.debug("Proxy client connected from %s:%s", addr[0], addr[1])
            threading.Thread(
                target=self._handle_client,
                args=(client, addr),
                daemon=True,
            ).start()

    def _handle_client(self, client: socket.socket, addr) -> None:
        upstream: Optional[socket.socket] = None
        try:
            client.settimeout(60)
            request_data = self._recv_until_headers(client)
            if not request_data:
                return

            header_end = request_data.find(b"\r\n\r\n")
            if header_end < 0:
                return
            header_block = request_data[header_end - 2000 if header_end > 2000 else 0 : header_end]
            header_block = request_data[:header_end].decode("iso-8859-1", errors="replace")
            lines = header_block.split("\r\n")
            if not lines:
                return

            request_line = lines[0]
            parts = request_line.split()
            if len(parts) < 2:
                return

            method, target = parts[0].upper(), parts[1]
            logger.debug("Proxy request from %s:%s — %s %s", addr[0], addr[1], method, target[:80])

            upstream = socket.create_connection(
                (self.upstream_host, self.upstream_port),
                timeout=60,
            )
            upstream.settimeout(60)

            if method == "CONNECT":
                upstream.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
                response = self._recv_until_headers(upstream)
                status_line = response.split(b"\r\n", 1)[0] if response else b""
                if not response or b"200" not in status_line:
                    logger.warning("Upstream CONNECT failed for %s — %s", target, status_line[:80])
                    client.sendall(response or b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                    return
                client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                if b"\r\n\r\n" in response:
                    extra = response.split(b"\r\n\r\n", 1)[1]
                    if extra:
                        upstream.sendall(extra)
                self.connections_handled += 1
                self._pipe(client, upstream)
                return

            upstream.sendall(request_data)
            self.connections_handled += 1
            self._pipe(client, upstream)
        except Exception as exc:
            logger.warning("Proxy relay error from %s:%s — %s", addr[0], addr[1], exc)
        finally:
            for sock in (client, upstream):
                if sock:
                    try:
                        sock.close()
                    except OSError:
                        pass

    def _recv_until_headers(self, sock: socket.socket) -> bytes:
        data = b""
        while b"\r\n\r\n" not in data and len(data) < BUFFER_SIZE * 4:
            chunk = sock.recv(BUFFER_SIZE)
            if not chunk:
                break
            data += chunk
        return data

    def _pipe(self, a: socket.socket, b: socket.socket) -> None:
        sockets = [a, b]
        while True:
            try:
                readable, _, exceptional = select.select(sockets, [], sockets, 120)
            except (ValueError, OSError):
                break
            if exceptional:
                break
            if not readable:
                break
            for sock in readable:
                other = b if sock is a else a
                try:
                    data = sock.recv(BUFFER_SIZE)
                except OSError:
                    return
                if not data:
                    return
                try:
                    other.sendall(data)
                except OSError:
                    return
