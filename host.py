"""Lado que e acessado: transmite a tela e aplica mouse/teclado recebidos.

A conexao de video autentica com a senha e abre a sessao; a de controle
entra na mesma sessao com um codigo de uso unico recebido pela primeira.
So existe uma sessao por vez.
"""

import io
import json
import os
import queue
import secrets
import select
import socket
import threading
import time

import mss
from PIL import Image
from pynput.keyboard import Controller as KeyboardController, Key
from pynput.mouse import Button, Controller as MouseController

from area_transferencia import is_valid_text
from common import (
    DEFAULT_CONTROL_PORT,
    DEFAULT_VIDEO_PORT,
    FRAME_CLIPBOARD,
    FRAME_IMAGE,
    FRAME_KEEPALIVE,
    PROTOCOL_VERSION,
    recv_json,
    send_frame,
    send_json,
)
from seguranca import (
    AttemptLimiter,
    create_server_context,
    derive_key,
    make_proof,
    proof_matches,
)

mouse = MouseController()
keyboard = KeyboardController()

HANDSHAKE_TIMEOUT = 10
SEND_TIMEOUT = 10
# Conexoes que ainda nao provaram conhecer a senha.
MAX_PENDING_PER_IP = 5
MAX_PENDING = 50
PENDING_TIMEOUT = 15
# Folga para o texto da area de transferencia, que cresce ao virar JSON.
MAX_EVENT_BUFFER = 8 * 1024 * 1024

BUTTON_MAP = {"left": Button.left, "right": Button.right, "middle": Button.middle}

SPECIAL_KEYS = {
    "enter": Key.enter,
    "esc": Key.esc,
    "space": Key.space,
    "tab": Key.tab,
    "backspace": Key.backspace,
    "shift": Key.shift,
    "control": Key.ctrl,
    "alt": Key.alt,
    "super": Key.cmd,
    "up": Key.up,
    "down": Key.down,
    "left": Key.left,
    "right": Key.right,
    "delete": Key.delete,
    "insert": Key.insert,
    "home": Key.home,
    "end": Key.end,
    "page_up": Key.page_up,
    "page_down": Key.page_down,
    "caps_lock": Key.caps_lock,
    "num_lock": Key.num_lock,
    "scroll_lock": Key.scroll_lock,
    "print_screen": Key.print_screen,
    "pause": Key.pause,
    "menu": Key.menu,
    **{f"f{n}": getattr(Key, f"f{n}") for n in range(1, 13)},
}


def resolve_key(name):
    if not isinstance(name, str):
        return None
    if len(name) == 1:
        return name
    return SPECIAL_KEYS.get(name)


def close_socket(sock) -> None:
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)  # acorda quem estiver lendo
    except (OSError, ValueError):
        pass
    try:
        sock.close()
    except OSError:
        pass


class InputApplier:
    """Aplica os eventos recebidos e lembra o que ficou pressionado, para
    soltar tudo se a conexao cair no meio de um clique ou atalho."""

    def __init__(self, origin=(0, 0)):
        self.origin = origin  # canto do monitor transmitido
        self._pressed = {}  # (controlador, tecla/botao) -> controlador

    def apply(self, event) -> None:
        if not isinstance(event, dict):
            return
        etype = event.get("type")
        if etype == "move":
            mouse.position = (
                int(event["x"]) + self.origin[0], int(event["y"]) + self.origin[1],
            )
        elif etype == "click":
            self._press_or_release(mouse, BUTTON_MAP.get(event.get("button")), event)
        elif etype == "scroll":
            mouse.scroll(int(event.get("dx", 0)), int(event.get("dy", 0)))
        elif etype == "key":
            self._press_or_release(keyboard, resolve_key(event.get("key")), event)

    def _press_or_release(self, controller, target, event) -> None:
        if target is None:
            return
        if event.get("pressed"):
            self._pressed[(id(controller), target)] = controller
            controller.press(target)
        else:
            self._pressed.pop((id(controller), target), None)
            controller.release(target)

    def release_all(self) -> None:
        pressed, self._pressed = self._pressed, {}
        for (_, target), controller in pressed.items():
            try:
                controller.release(target)
            except Exception:
                pass


class Session:
    def __init__(self, ip: str, video):
        self.ip = ip
        self.token = secrets.token_hex(16)
        self.video = video
        self.control = None
        self.outgoing_clipboard = queue.Queue()
        self.closed = threading.Event()

    def close(self) -> None:
        self.closed.set()
        close_socket(self.video)
        close_socket(self.control)


class PendingConnections:
    """Limita quantas conexoes sem senha ficam abertas, e por quanto tempo."""

    def __init__(self):
        self._lock = threading.Lock()
        self._ips = []

    def enter(self, ip: str) -> bool:
        with self._lock:
            if len(self._ips) >= MAX_PENDING or self._ips.count(ip) >= MAX_PENDING_PER_IP:
                return False
            self._ips.append(ip)
            return True

    def leave(self, ip: str) -> None:
        with self._lock:
            self._ips.remove(ip)


class Connection:
    """Uma conexao recebida; conta como pendente ate authenticated()."""

    def __init__(self, sock, ip: str, pending: PendingConnections):
        self.sock = sock
        self.ip = ip
        self._pending = pending
        self._lock = threading.Lock()
        self._waiting = True
        self._timer = threading.Timer(PENDING_TIMEOUT, self._expire)
        self._timer.daemon = True
        self._timer.start()

    def _expire(self) -> None:
        with self._lock:
            if self._waiting:
                close_socket(self.sock)

    def authenticated(self) -> None:
        with self._lock:
            if not self._waiting:
                return
            self._waiting = False
        self._timer.cancel()
        self._pending.leave(self.ip)

    def close(self) -> None:
        close_socket(self.sock)
        self.authenticated()


class Host:
    """on_request(ip, desistiu) -> bool: pergunta se a conexao e permitida
    (bloqueante); "desistiu" e um Event ativado se quem pediu for embora.
    on_session(ip ou None): avisa quando um acesso comeca ou termina.
    on_clipboard(texto): grava na area de transferencia; deve retornar so
    depois de gravar, para um Ctrl+V logo em seguida colar o texto certo.
    Todos sao chamados fora da thread da interface."""

    def __init__(self, password: str, on_request=None, on_session=None, on_clipboard=None,
                 monitor=1, quality=60, fps=15, bind="0.0.0.0",
                 video_port=DEFAULT_VIDEO_PORT, control_port=DEFAULT_CONTROL_PORT):
        self.on_request = on_request or (lambda ip, gone: True)
        self.on_session = on_session or (lambda ip: None)
        self.on_clipboard = on_clipboard or (lambda text: None)
        self.monitor = monitor
        self.quality = quality
        self.fps = fps
        self.bind = bind
        self.video_port = video_port
        self.control_port = control_port
        self.limiter = AttemptLimiter()
        self._pending = PendingConnections()
        self._lock = threading.Lock()
        self._session = None
        self._context, self._cert = create_server_context()
        self.set_password(password)

    def set_password(self, password: str) -> None:
        """Troca a senha e encerra o acesso em andamento, se houver."""
        salt = os.urandom(16)
        credentials = (salt, derive_key(password, salt))
        with self._lock:
            self._credentials = credentials
        self.disconnect()

    def disconnect(self) -> None:
        with self._lock:
            session = self._session
        if session:
            session.close()

    def send_clipboard(self, text: str) -> None:
        with self._lock:
            session = self._session
        if session:
            session.outgoing_clipboard.put(text)

    def start(self) -> None:
        video_sock = self._make_listener(self.video_port)
        try:
            control_sock = self._make_listener(self.control_port)
        except OSError:
            video_sock.close()
            raise
        for sock, handler in ((video_sock, self._handle_video), (control_sock, self._handle_control)):
            threading.Thread(target=self._serve_forever, args=(sock, handler), daemon=True).start()

    def _make_listener(self, port: int) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # No Windows, SO_REUSEADDR deixaria outro programa (ou uma segunda
        # copia do app) abrir a mesma porta ao mesmo tempo.
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((self.bind, port))
            sock.listen(5)
        except OSError:
            sock.close()
            raise
        return sock

    def _serve_forever(self, sock, handler) -> None:
        while True:
            try:
                conn, addr = sock.accept()
            except OSError:
                time.sleep(0.2)
                continue
            if not self._pending.enter(addr[0]):
                close_socket(conn)
                continue
            threading.Thread(target=self._run, args=(conn, addr[0], handler), daemon=True).start()

    def _run(self, conn, ip: str, handler) -> None:
        connection = Connection(conn, ip, self._pending)
        try:
            conn.settimeout(HANDSHAKE_TIMEOUT)
            connection.sock = self._context.wrap_socket(
                conn, server_side=True, do_handshake_on_connect=False
            )
            connection.sock.do_handshake()
            handler(connection)
        except (OSError, ValueError):
            pass  # conexao caiu ou o outro lado nao fala o protocolo
        finally:
            connection.close()

    # ----- video: senha, autorizacao e transmissao -----

    def _handle_video(self, connection: Connection) -> None:
        conn, ip = connection.sock, connection.ip
        with self._lock:
            salt, key = self._credentials
        nonce = secrets.token_hex(16)
        send_json(conn, {"version": PROTOCOL_VERSION, "salt": salt.hex(), "nonce": nonce})
        hello = recv_json(conn)
        if hello.get("version") != PROTOCOL_VERSION:
            send_json(conn, {"status": "version"})
            return

        if not self.limiter.try_acquire(ip):
            send_json(conn, {"status": "blocked"})
            return
        if not proof_matches(make_proof(key, "cliente", nonce, self._cert), hello.get("proof")):
            send_json(conn, {"status": "wrong"})
            return
        self.limiter.success(ip)
        connection.authenticated()

        session = Session(ip, conn)
        with self._lock:
            # A senha pode ter sido trocada enquanto a prova chegava.
            stale = self._credentials[1] is not key
            busy = self._session is not None
            if not stale and not busy:
                self._session = session
        if stale or busy:
            send_json(conn, {"status": "wrong" if stale else "busy"})
            return

        try:
            if not self._ask(session):
                send_json(conn, {"status": "denied"})
                return
            if session.closed.is_set():
                return
            send_json(conn, {
                "status": "ok",
                "proof": make_proof(key, "servidor", str(hello.get("nonce")), self._cert),
                "token": session.token,
            })
            self.on_session(ip)
            try:
                self._stream(session)
            finally:
                self.on_session(None)
        finally:
            session.close()
            with self._lock:
                self._session = None

    def _ask(self, session: Session) -> bool:
        """Pede a autorizacao e, enquanto isso, percebe se quem pediu foi
        embora, para nao deixar o computador ocupado a toa."""
        answered = threading.Event()

        def watch() -> None:
            while not answered.is_set() and not session.closed.is_set():
                try:
                    # Nada e enviado por quem espera: se ha algo para ler, e
                    # o fim da conexao. So select, pois ler e escrever no
                    # mesmo socket TLS em duas threads nao e seguro.
                    if select.select([session.video], [], [], 0.2)[0]:
                        session.closed.set()
                except (OSError, ValueError):
                    session.closed.set()

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        try:
            return self.on_request(session.ip, session.closed)
        finally:
            answered.set()
            watcher.join()

    def _monitor(self, sct) -> dict:
        index = self.monitor if 0 <= self.monitor < len(sct.monitors) else 1
        return sct.monitors[index]

    def _stream(self, session: Session) -> None:
        interval = 1.0 / self.fps
        session.video.settimeout(SEND_TIMEOUT)
        with mss.MSS() as sct:
            while not session.closed.is_set():
                start = time.monotonic()
                while not session.outgoing_clipboard.empty():
                    text = session.outgoing_clipboard.get()
                    send_frame(session.video, FRAME_CLIPBOARD, text.encode("utf-8", "replace"))
                try:
                    shot = sct.grab(self._monitor(sct))
                except mss.exception.ScreenShotError:
                    # O Windows recusa a captura durante bloqueio de tela/UAC.
                    send_frame(session.video, FRAME_KEEPALIVE, b"")
                    session.closed.wait(0.5)
                    continue
                image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                buf = io.BytesIO()
                image.save(buf, format="JPEG", quality=self.quality)
                send_frame(session.video, FRAME_IMAGE, buf.getvalue())
                session.closed.wait(max(0.0, interval - (time.monotonic() - start)))

    # ----- controle: mouse e teclado -----

    def _handle_control(self, connection: Connection) -> None:
        conn, ip = connection.sock, connection.ip
        token = recv_json(conn).get("token")
        with self._lock:
            session = self._session
            ok = (
                session is not None and session.ip == ip and session.control is None
                and proof_matches(session.token, token)
            )
            if ok:
                session.control = conn
        send_json(conn, {"status": "ok" if ok else "denied"})
        if not ok:
            return
        connection.authenticated()

        with mss.MSS() as sct:
            monitor = self._monitor(sct)
        applier = InputApplier((monitor["left"], monitor["top"]))
        try:
            conn.settimeout(None)
            self._read_events(conn, applier, session)
        finally:
            applier.release_all()
            session.close()

    def _read_events(self, conn, applier: InputApplier, session: Session) -> None:
        buf = b""
        while not session.closed.is_set():
            chunk = conn.recv(65536)
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if session.closed.is_set():
                    return
                try:
                    event = json.loads(line.decode("utf-8"))
                    if isinstance(event, dict) and event.get("type") == "clipboard":
                        if is_valid_text(event.get("text")):
                            self.on_clipboard(event["text"])
                    else:
                        applier.apply(event)
                except Exception:
                    continue  # um evento ruim nao pode derrubar o controle
            if len(buf) > MAX_EVENT_BUFFER:
                return
