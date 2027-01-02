"""Lado que acessa: conecta em outro computador, mostra a tela dele numa
janela e envia mouse/teclado."""

import io
import json
import secrets
import socket
import sys
import threading
import tkinter as tk

from PIL import Image, ImageTk

from area_transferencia import CHECK_INTERVAL_MS, ClipboardSync, is_valid_text
from common import (
    FRAME_CLIPBOARD,
    FRAME_IMAGE,
    PROTOCOL_VERSION,
    recv_frame,
    recv_json,
    send_json,
)
from seguranca import create_client_context, derive_key, make_proof, proof_matches
from teclado import KeyForwarder

CONNECT_TIMEOUT = 5
# Precisa ser maior que o prazo para a pessoa do outro lado autorizar.
AUTHORIZATION_TIMEOUT = 45
VIDEO_TIMEOUT = 15

VERSION_MESSAGE = (
    "Os dois computadores estão com versões diferentes do programa. "
    "Instale a mesma versão nos dois."
)

STATUS_MESSAGES = {
    "version": VERSION_MESSAGE,
    "wrong": "Senha incorreta.",
    "blocked": "Muitas tentativas erradas. Aguarde um minuto e tente de novo.",
    "denied": "O acesso não foi autorizado no outro computador.",
    "busy": "O outro computador já está sendo acessado por alguém.",
}


class ConnectionFailed(Exception):
    """Falha ao conectar; a mensagem pode ser mostrada ao usuário."""


def _open_tls(host: str, port: int):
    sock = socket.create_connection((host, port), timeout=CONNECT_TIMEOUT)
    try:
        return create_client_context().wrap_socket(sock)
    except (OSError, ValueError) as exc:
        # Alguem atendeu na porta, mas nao fala TLS: versoes antigas do
        # programa ora encerram a conexao, ora ficam mudas.
        sock.close()
        raise ConnectionFailed(
            "O outro computador respondeu, mas não completou a conexão segura. "
            "Ele deve estar com uma versão antiga do programa: instale a mesma versão nos dois."
        ) from exc


def _check_status(reply: dict) -> None:
    status = reply.get("status")
    if status != "ok":
        raise ConnectionFailed(STATUS_MESSAGES.get(status, "Resposta inesperada do outro computador."))


def open_connection(host: str, password: str, video_port: int, control_port: int):
    """Conecta e autentica. Retorna (socket de video, socket de controle).
    Bloqueia ate a pessoa do outro lado autorizar; use fora da interface."""
    socks = []
    try:
        video = _open_tls(host, video_port)
        socks.append(video)
        cert = video.getpeercert(binary_form=True)
        challenge = recv_json(video)
        if challenge.get("version") != PROTOCOL_VERSION:
            raise ConnectionFailed(VERSION_MESSAGE)
        key = derive_key(password, bytes.fromhex(challenge["salt"]))
        nonce = secrets.token_hex(16)
        send_json(video, {
            "version": PROTOCOL_VERSION, "nonce": nonce,
            "proof": make_proof(key, "cliente", challenge["nonce"], cert),
        })
        video.settimeout(AUTHORIZATION_TIMEOUT)
        reply = recv_json(video)
        _check_status(reply)
        # O outro lado tambem precisa provar que conhece a senha.
        if not proof_matches(make_proof(key, "servidor", nonce, cert), reply.get("proof")):
            raise ConnectionFailed("Não foi possível confirmar a identidade do outro computador.")
        video.settimeout(VIDEO_TIMEOUT)

        control = _open_tls(host, control_port)
        socks.append(control)
        send_json(control, {"token": reply["token"]})
        _check_status(recv_json(control))
        return video, control
    except BaseException as exc:
        for sock in socks:
            sock.close()
        if isinstance(exc, TimeoutError):
            raise ConnectionFailed("O outro computador não respondeu.") from exc
        if isinstance(exc, OSError):
            raise ConnectionFailed(
                f"Verifique o IP e se o programa está aberto no outro computador.\n\n{exc}"
            ) from exc
        if isinstance(exc, (ValueError, KeyError, TypeError)):
            raise ConnectionFailed("O outro computador encerrou a conexão.") from exc
        raise


# ---------- Redireciona Alt+Tab, Alt+F4 e tecla Windows para a maquina remota ----------

_VK_TAB = 0x09
_VK_F4 = 0x73
_VK_LWIN = 0x5B
_VK_RWIN = 0x5C
_VK_LALT = 0xA4
_VK_SNAPSHOT = 0x2C  # Print Screen; o Windows nao a entrega a janela

IS_WINDOWS = sys.platform.startswith("win")

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.windll.user32

    _WH_KEYBOARD_LL = 13
    _WM_KEYDOWN = 0x0100
    _WM_KEYUP = 0x0101
    _WM_SYSKEYDOWN = 0x0104
    _WM_SYSKEYUP = 0x0105
    _VK_MENU = 0x12

    class _KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("vkCode", wintypes.DWORD),
            ("scanCode", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_void_p),
        ]

    _LowLevelKeyboardProc = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_int, wintypes.WPARAM, ctypes.POINTER(_KBDLLHOOKSTRUCT)
    )

    _user32.SetWindowsHookExW.restype = wintypes.HANDLE
    _user32.SetWindowsHookExW.argtypes = [
        ctypes.c_int, _LowLevelKeyboardProc, wintypes.HINSTANCE, wintypes.DWORD,
    ]
    _user32.CallNextHookEx.restype = ctypes.c_long
    _user32.CallNextHookEx.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, ctypes.POINTER(_KBDLLHOOKSTRUCT),
    ]
    _user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]


class AltTabRedirector:
    """No Windows, impede que Alt+Tab, Alt+F4 e a tecla Windows ajam
    na maquina local enquanto uma janela de visualizacao remota estiver em
    primeiro plano, encaminhando essas teclas para a maquina remota em vez
    disso. Sem isso, o Windows local intercepta Alt+Tab antes mesmo do
    aplicativo receber o evento, e o alternador de janelas local aparece
    por cima em vez do comando chegar na maquina remota.

    Usa os eventos de foco do proprio Tkinter (<FocusIn>/<FocusOut>) para
    saber se a janela de visualizacao esta ativa, em vez de comparar o
    identificador de janela do Tk com GetForegroundWindow do Windows -
    essa comparacao direta se mostrou pouco confiavel na pratica.
    """

    _active_keys = None  # KeyForwarder da janela em uso
    _hook_handle = None
    _hook_proc = None

    @classmethod
    def activate(cls, keys: KeyForwarder) -> None:
        if not IS_WINDOWS:
            return
        cls._active_keys = keys
        if cls._hook_handle is None:
            try:
                cls._hook_proc = _LowLevelKeyboardProc(cls._callback)
                cls._hook_handle = _user32.SetWindowsHookExW(
                    _WH_KEYBOARD_LL, cls._hook_proc, None, 0
                ) or None
            except OSError:
                cls._hook_handle = None

    @classmethod
    def deactivate(cls, keys: KeyForwarder) -> None:
        if not IS_WINDOWS:
            return
        if cls._active_keys is keys:
            cls._active_keys = None

    @classmethod
    def redirect(cls, vk: int, down: bool, alt_down: bool) -> bool:
        """Envia a tecla para a maquina remota, se for o caso. Retorna se o
        Windows local deve ignora-la."""
        keys = cls._active_keys
        if keys is None:
            return False
        # O Alt esquerdo e capturado inteiro: se o Windows visse o Alt ser
        # apertado e solto sozinho, abriria o menu da janela e as teclas
        # seguintes iriam para o menu. O direito passa, por causa do AltGr.
        name = {
            _VK_LWIN: "super", _VK_RWIN: "super", _VK_LALT: "alt",
            _VK_TAB: "tab", _VK_F4: "f4", _VK_SNAPSHOT: "print_screen",
        }.get(vk)
        if name is None:
            return False
        if down and name in ("tab", "f4") and not alt_down:
            return False  # sem Alt (direito), a janela recebe normalmente
        if not down and not keys.is_captured(name):
            # Apertada antes de a janela ter o foco: o Windows local viu
            # apertar e precisa ver soltar.
            return False
        keys.send_captured(name, down)
        return True

    @classmethod
    def _callback(cls, code, wparam, lparam):
        if code == 0 and cls._active_keys is not None:
            try:
                vk = lparam.contents.vkCode
                down = wparam in (_WM_KEYDOWN, _WM_SYSKEYDOWN)
                if cls.redirect(vk, down, bool(_user32.GetAsyncKeyState(_VK_MENU) & 0x8000)):
                    return 1
            except Exception:
                pass
        return _user32.CallNextHookEx(cls._hook_handle, code, wparam, lparam)


# ---------- Lado cliente: janela que mostra e controla o computador remoto ----------

class ViewerWindow(tk.Toplevel):
    MAX_INITIAL_SIZE = (1024, 768)
    MIN_SIZE = (320, 240)

    def __init__(self, master, host: str, video_sock, control_sock, on_lost=None,
                 share_clipboard=lambda: True):
        super().__init__(master)
        self.title(f"Acesso Remoto - {host}")
        self.label = tk.Label(self, bg="black")
        self.label.pack(fill="both", expand=True)
        self.minsize(*self.MIN_SIZE)

        self.host = host
        self.video_sock = video_sock
        self.control_sock = control_sock
        self.on_lost = on_lost  # chamado se a conexao cair sozinha
        self._closed = False
        self._poll_timer = None
        self._clipboard_timer = None

        # A thread de video so guarda o ultimo frame; quem desenha e a
        # thread da interface. Se ela atrasar, frames velhos sao descartados.
        self._frame_lock = threading.Lock()
        self._latest_frame = None
        self._received_text = None
        self._lost = False

        # Tamanho real da tela remota (definido ao chegar o primeiro frame),
        # tamanho com que a imagem foi exibida por ultimo e deslocamento
        # (a imagem fica centralizada quando a proporcao da janela nao bate
        # com a da tela remota) - usados para converter as coordenadas do
        # mouse na janela para coordenadas da tela remota.
        self.remote_size = None
        self.display_size = None
        self.display_offset = (0, 0)

        self.keys = KeyForwarder(self.send_event)

        self.share_clipboard = share_clipboard
        self.clipboard = ClipboardSync(self)
        self._focused = False

        self.label.bind("<Motion>", self.on_motion)
        self.label.bind("<Button-1>", lambda e: self.on_click("left", True))
        self.label.bind("<ButtonRelease-1>", lambda e: self.on_click("left", False))
        self.label.bind("<Button-3>", lambda e: self.on_click("right", True))
        self.label.bind("<ButtonRelease-3>", lambda e: self.on_click("right", False))
        self.label.bind("<Button-2>", lambda e: self.on_click("middle", True))
        self.label.bind("<ButtonRelease-2>", lambda e: self.on_click("middle", False))
        self.label.bind("<MouseWheel>", self.on_scroll)
        if self.tk.call("tk", "windowingsystem") == "x11":
            # No Linux a rolagem chega como os botoes 4 e 5 do mouse.
            self.label.bind("<Button-4>", lambda e: self.scroll(1))
            self.label.bind("<Button-5>", lambda e: self.scroll(-1))
        self.bind("<KeyPress>", self.keys.press)
        self.bind("<KeyRelease>", self.keys.release)
        self.bind("<FocusIn>", self.on_focus_in)
        self.bind("<FocusOut>", self.on_focus_out)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        # Uma janela Toplevel nao recebe foco de teclado automaticamente no
        # Windows; sem isso, o video/mouse funcionam mas as teclas nunca
        # chegam a esta janela.
        self.after(150, self.focus_force)

        threading.Thread(target=self.video_loop, daemon=True).start()
        self._poll()
        self._check_clipboard()

    def video_loop(self) -> None:
        try:
            while True:
                frame = recv_frame(self.video_sock)
                if frame is None:
                    break
                kind, data = frame
                if kind == FRAME_CLIPBOARD:
                    text = data.decode("utf-8", "replace")
                    with self._frame_lock:
                        self._received_text = text
                    continue
                if kind != FRAME_IMAGE:
                    continue
                image = Image.open(io.BytesIO(data))
                image.load()
                with self._frame_lock:
                    self._latest_frame = image
        except (OSError, ValueError):
            pass
        self._lost = True

    def _poll(self) -> None:
        if self._closed:
            return
        with self._frame_lock:
            image, self._latest_frame = self._latest_frame, None
            text, self._received_text = self._received_text, None
        if is_valid_text(text) and self.share_clipboard():
            self.clipboard.put(text)
        if image is not None:
            self._set_image(image)
        if self._lost:
            self.on_close()
            if self.on_lost:
                self.on_lost()
            return
        self._poll_timer = self.after(15, self._poll)

    def _set_image(self, image) -> None:
        first = self.remote_size is None
        self.remote_size = image.size  # pode mudar se a resolucao mudar
        if first:
            self._set_initial_geometry(image.size)

        remote_w, remote_h = self.remote_size
        target_w = max(self.label.winfo_width(), 1)
        target_h = max(self.label.winfo_height(), 1)
        scale = min(target_w / remote_w, target_h / remote_h)
        display_size = (max(int(remote_w * scale), 1), max(int(remote_h * scale), 1))
        if display_size != image.size:
            image = image.resize(display_size, Image.BILINEAR)
        self.display_size = display_size
        self.display_offset = ((target_w - display_size[0]) // 2, (target_h - display_size[1]) // 2)

        photo = ImageTk.PhotoImage(image)
        self.label.configure(image=photo)
        self.label.image = photo

    def _set_initial_geometry(self, remote_size) -> None:
        remote_w, remote_h = remote_size
        max_w, max_h = self.MAX_INITIAL_SIZE
        scale = min(max_w / remote_w, max_h / remote_h, 1.0)
        self.geometry(f"{int(remote_w * scale)}x{int(remote_h * scale)}")
        self.update_idletasks()

    def send_event(self, event: dict) -> None:
        try:
            self.control_sock.sendall((json.dumps(event) + "\n").encode("utf-8"))
        except (OSError, ValueError):
            pass

    def _to_remote_coords(self, x: int, y: int):
        if not self.remote_size or not self.display_size:
            return x, y
        remote_w, remote_h = self.remote_size
        display_w, display_h = self.display_size
        offset_x, offset_y = self.display_offset
        image_x = max(0, min(x - offset_x, display_w - 1))
        image_y = max(0, min(y - offset_y, display_h - 1))
        remote_x = int(image_x * remote_w / display_w)
        remote_y = int(image_y * remote_h / display_h)
        return max(0, min(remote_x, remote_w - 1)), max(0, min(remote_y, remote_h - 1))

    def on_motion(self, event) -> None:
        x, y = self._to_remote_coords(event.x, event.y)
        self.send_event({"type": "move", "x": x, "y": y})

    def on_click(self, button: str, pressed: bool) -> None:
        if pressed:
            self.focus_force()
        self.send_event({"type": "click", "button": button, "pressed": pressed})

    def on_scroll(self, event) -> None:
        self.scroll(1 if event.delta > 0 else -1)

    def scroll(self, direction: int) -> None:
        self.send_event({"type": "scroll", "dx": 0, "dy": direction})

    def _check_clipboard(self) -> None:
        if self._closed:
            return
        self._send_clipboard()
        self._clipboard_timer = self.after(CHECK_INTERVAL_MS, self._check_clipboard)

    def _send_clipboard(self) -> None:
        # So com a janela em uso: o que e copiado aqui enquanto se trabalha
        # em outros programas nao vai para a outra maquina a cada copia.
        if not self._focused or not self.share_clipboard():
            return
        text = self.clipboard.take_new()
        if text is not None:
            self.send_event({"type": "clipboard", "text": text})

    def on_focus_in(self, _event) -> None:
        AltTabRedirector.activate(self.keys)
        self._focused = True
        self._send_clipboard()

    def on_focus_out(self, _event) -> None:
        self._focused = False
        AltTabRedirector.deactivate(self.keys)
        self.keys.release_all()

    def on_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for timer in (self._poll_timer, self._clipboard_timer):
            if timer is not None:
                self.after_cancel(timer)
        AltTabRedirector.deactivate(self.keys)
        self.keys.release_all()
        for sock in (self.control_sock, self.video_sock):
            try:
                sock.shutdown(socket.SHUT_RDWR)  # acorda a thread de video
            except (OSError, ValueError):
                pass
            sock.close()
        self.destroy()
