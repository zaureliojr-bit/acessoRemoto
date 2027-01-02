"""Protocolo compartilhado entre quem e acessado (host.py) e quem acessa
(visualizador.py)."""

import json
import struct


DEFAULT_VIDEO_PORT = 5000
DEFAULT_CONTROL_PORT = 5001

# Aumentar quando uma mudanca impedir versoes diferentes de conversar.
PROTOCOL_VERSION = 2

MAX_LINE = 4096
MAX_FRAME = 64 * 1024 * 1024


def send_line(sock, text: str) -> None:
    sock.sendall((text + "\n").encode("utf-8"))


def recv_line(sock) -> str:
    chars = bytearray()
    while True:
        c = sock.recv(1)
        if not c or c == b"\n":
            break
        chars.extend(c)
        if len(chars) > MAX_LINE:
            raise ValueError("linha longa demais")
    return chars.decode("utf-8")


def send_json(sock, data: dict) -> None:
    send_line(sock, json.dumps(data))


def recv_json(sock) -> dict:
    """Le uma mensagem JSON. Gera ValueError se a conexao caiu ou se o
    conteudo nao for um objeto JSON."""
    data = json.loads(recv_line(sock))
    if not isinstance(data, dict):
        raise ValueError("mensagem invalida")
    return data


def recvn(sock, n: int):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


# Tipos de mensagem no canal de video (de quem e acessado para quem acessa).
FRAME_IMAGE = b"I"
FRAME_CLIPBOARD = b"C"
FRAME_KEEPALIVE = b"K"  # sem imagem no momento, mas a conexao segue viva


def send_frame(sock, kind: bytes, data: bytes) -> None:
    sock.sendall(struct.pack(">cI", kind, len(data)) + data)


def recv_frame(sock):
    """Retorna (tipo, dados), ou None se a conexao terminou."""
    header = recvn(sock, 5)
    if not header:
        return None
    kind, length = struct.unpack(">cI", header)
    if length > MAX_FRAME:
        raise ValueError("frame grande demais")
    data = recvn(sock, length)
    return None if data is None else (kind, data)
