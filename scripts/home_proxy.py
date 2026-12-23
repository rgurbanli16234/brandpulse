#!/usr/bin/env python3
"""Local authenticating forward proxy for the Instagram (instagrapi) traffic.

Instagram challenges logins and API calls that come from data-centre IPs (Render,
AWS, ...). This script turns a *home* connection into a residential proxy: run it
on a machine on your home network, expose the port through a tunnel, and point the
backend at it with ``INSTAGRAM_PROXY_URL``.

It is a single file with no third-party dependencies (Python 3.9+ stdlib only) and
speaks both plain HTTP and HTTPS (via CONNECT). Every request must authenticate
with HTTP Basic credentials taken from the ``PROXY_USER`` / ``PROXY_PASS``
environment variables.

-------------------------------------------------------------------------------
HOW TO RUN
-------------------------------------------------------------------------------
1. Choose the credentials the proxy will require. There are no defaults — if
   either variable is missing the script refuses to start.

     PowerShell (Windows):
         $env:PROXY_USER="myuser"; $env:PROXY_PASS="a-long-random-password"
     bash / zsh:
         export PROXY_USER=myuser PROXY_PASS=a-long-random-password

2. Start the proxy (it listens on 127.0.0.1:8888 only — never exposed directly):

     python scripts/home_proxy.py

3. Expose it to the internet with ONE command. Pick either option:

     Windows' built-in OpenSSH (no install, nothing to sign up for):
         ssh -p 443 -R0:127.0.0.1:8888 tcp@a.pinggy.io
       Pinggy prints a public endpoint, e.g.  tcp://rnfxs-1-2-3-4.a.free.pinggy.link:39873

     ngrok:
         ngrok tcp 8888
       ngrok prints a "Forwarding  tcp://0.tcp.ngrok.io:12345" line.

4. On Render, set a single environment variable to the tunnel endpoint, embedding
   the same credentials you used in step 1:

     INSTAGRAM_PROXY_URL=http://myuser:a-long-random-password@<tunnel-host>:<tunnel-port>

   e.g. INSTAGRAM_PROXY_URL=http://myuser:a-long-random-password@0.tcp.ngrok.io:12345

5. Check it works locally before pointing Render at it (the printed IP is the one
   Instagram will see — it should be your home IP, not the server's):

     curl -x http://myuser:a-long-random-password@127.0.0.1:8888 https://api.ipify.org

The tunnel host/port change every time the SSH or ngrok command restarts, so
re-run step 3 and update INSTAGRAM_PROXY_URL whenever that happens.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import hmac
import os
import sys
from urllib.parse import urlsplit

# Only ever bound to the loopback interface; the tunnel does the public exposure.
LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 8888

# Guardrails so a hostile client cannot make us buffer unbounded header data.
MAX_HEADER_BYTES = 64 * 1024
BUFFER_SIZE = 64 * 1024

_NEED_AUTH = (
    b"HTTP/1.1 407 Proxy Authentication Required\r\n"
    b"Proxy-Authenticate: Basic realm=\"home-proxy\"\r\n"
    b"Content-Length: 0\r\n"
    b"Connection: close\r\n\r\n"
)
_BAD_GATEWAY = b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
_BAD_REQUEST = b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
_CONNECT_OK = b"HTTP/1.1 200 Connection established\r\n\r\n"


def _credentials() -> tuple[str, str]:
    user = os.environ.get("PROXY_USER", "")
    password = os.environ.get("PROXY_PASS", "")
    if not user or not password:
        sys.stderr.write(
            "PROXY_USER and PROXY_PASS must both be set before starting the proxy.\n"
            "  PowerShell: $env:PROXY_USER=\"me\"; $env:PROXY_PASS=\"secret\"\n"
            "  bash:       export PROXY_USER=me PROXY_PASS=secret\n"
            "  then:       python scripts/home_proxy.py\n"
        )
        raise SystemExit(2)
    return user, password


async def _read_head(reader: asyncio.StreamReader) -> tuple[bytes, bytes] | None:
    """Read request headers up to the blank line; return (head, leftover) or None."""
    buf = bytearray()
    while b"\r\n\r\n" not in buf:
        chunk = await reader.read(4096)
        if not chunk:
            return None
        buf.extend(chunk)
        if len(buf) > MAX_HEADER_BYTES:
            return None
    head, _, leftover = bytes(buf).partition(b"\r\n\r\n")
    return head, leftover


def _parse_head(head: bytes) -> tuple[str, str, str, list[tuple[str, str]]]:
    """Split a raw request head into (method, target, version, header items).

    Header names keep their original casing here; callers build a lower-cased view
    when they need to look one up (authentication, Host detection).
    """
    lines = head.split(b"\r\n")
    parts = lines[0].decode("latin-1").split(" ")
    method = parts[0] if parts and parts[0] else ""
    target = parts[1] if len(parts) > 1 else ""
    version = parts[2] if len(parts) > 2 and parts[2] else "HTTP/1.1"

    items: list[tuple[str, str]] = []
    for line in lines[1:]:
        if b":" not in line:
            continue
        name, _, value = line.partition(b":")
        items.append((name.decode("latin-1").strip(), value.decode("latin-1").strip()))
    return method, target, version, items


def _lower_headers(items: list[tuple[str, str]]) -> dict[str, str]:
    return {name.lower(): value for name, value in items}


def _authorized(headers: dict[str, str], user: str, password: str) -> bool:
    raw = headers.get("proxy-authorization", "")
    scheme, _, token = raw.partition(" ")
    if scheme.lower() != "basic" or not token:
        return False
    try:
        decoded = base64.b64decode(token.strip(), validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return False
    got_user, sep, got_pass = decoded.partition(":")
    if not sep:
        return False
    # Constant-time compare so credentials are not leaked byte-by-byte.
    return hmac.compare_digest(got_user, user) and hmac.compare_digest(got_pass, password)


def _close(writer: asyncio.StreamWriter) -> None:
    try:
        writer.close()
    except Exception:  # already closed / transport gone — nothing useful to do
        pass


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Copy one direction of a tunnel until either side closes."""
    try:
        while True:
            data = await reader.read(BUFFER_SIZE)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    finally:
        _close(writer)


async def _handle_connect(
    target: str, client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter
) -> None:
    """Open a raw TCP tunnel for an HTTPS CONNECT request."""
    host, _, port_text = target.partition(":")
    try:
        port = int(port_text) if port_text else 443
    except ValueError:
        client_writer.write(_BAD_REQUEST)
        await client_writer.drain()
        _close(client_writer)
        return

    try:
        server_reader, server_writer = await asyncio.open_connection(host, port)
    except OSError:
        client_writer.write(_BAD_GATEWAY)
        await client_writer.drain()
        _close(client_writer)
        return

    client_writer.write(_CONNECT_OK)
    await client_writer.drain()
    await asyncio.gather(
        _pipe(client_reader, server_writer),
        _pipe(server_reader, client_writer),
    )


async def _handle_http(
    method: str,
    target: str,
    version: str,
    header_items: list[tuple[str, str]],
    leftover: bytes,
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
) -> None:
    """Forward a plain HTTP request (absolute-form URI) to its origin server."""
    parts = urlsplit(target)
    if not parts.hostname:
        client_writer.write(_BAD_REQUEST)
        await client_writer.drain()
        _close(client_writer)
        return

    host = parts.hostname
    port = parts.port or (443 if parts.scheme == "https" else 80)
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"

    try:
        server_reader, server_writer = await asyncio.open_connection(host, port)
    except OSError:
        client_writer.write(_BAD_GATEWAY)
        await client_writer.drain()
        _close(client_writer)
        return

    # Rewrite to origin-form and drop the hop-by-hop proxy headers.
    out = [f"{method} {path} {version}"]
    has_host = False
    for name, value in header_items:
        lowered = name.lower()
        if lowered in ("proxy-authorization", "proxy-connection"):
            continue
        if lowered == "host":
            has_host = True
        out.append(f"{name}: {value}")
    if not has_host:
        default_port = "" if port == 80 else f":{port}"
        out.append(f"Host: {host}{default_port}")
    head_bytes = ("\r\n".join(out) + "\r\n\r\n").encode("latin-1")

    server_writer.write(head_bytes)
    if leftover:
        server_writer.write(leftover)
    await server_writer.drain()

    await asyncio.gather(
        _pipe(client_reader, server_writer),
        _pipe(server_reader, client_writer),
    )


async def _handle(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    *,
    user: str,
    password: str,
) -> None:
    try:
        head_data = await _read_head(reader)
        if head_data is None:
            _close(writer)
            return
        head, leftover = head_data
        method, target, version, header_items = _parse_head(head)
        headers = _lower_headers(header_items)

        if not _authorized(headers, user, password):
            writer.write(_NEED_AUTH)
            await writer.drain()
            _close(writer)
            return

        if method.upper() == "CONNECT":
            await _handle_connect(target, reader, writer)
            return

        await _handle_http(method, target, version, header_items, leftover, reader, writer)
    except Exception:
        _close(writer)


async def _main() -> None:
    user, password = _credentials()
    handler = functools.partial(_handle, user=user, password=password)
    server = await asyncio.start_server(handler, LISTEN_HOST, LISTEN_PORT)
    listening = ", ".join(str(sock.getsockname()) for sock in (server.sockets or []))
    print(
        f"home_proxy listening on {listening} (user={user!r}). "
        "Expose it with an SSH/ngrok tunnel, then set INSTAGRAM_PROXY_URL.",
        flush=True,
    )
    async with server:
        await server.serve_forever()


def main() -> None:
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
