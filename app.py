"""Acesso Remoto - aplicativo unico (servidor + cliente) para uso em rede domestica.

Ao abrir, a janela ja fica pronta para ser acessada (mostra o IP local e
uma senha gerada automaticamente) e tambem permite conectar em outro
computador que esteja rodando este mesmo programa, informando o IP e a
senha exibidos na tela dele.
"""

import json
import math
import queue
import socket
import ssl
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk

import certifi

from area_transferencia import CHECK_INTERVAL_MS, ClipboardSync
from common import DEFAULT_CONTROL_PORT, DEFAULT_VIDEO_PORT
from host import Host
from seguranca import generate_password
from visualizador import ConnectionFailed, ViewerWindow, open_connection

try:
    from version import APP_VERSION
except ImportError:
    APP_VERSION = "dev"

GITHUB_REPO = "zaureliojr-bit/acessoRemoto"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"

# Em um .exe empacotado pelo PyInstaller, o Python embutido as vezes nao
# encontra a lista de certificados confiaveis do sistema para validar
# HTTPS ("unable to get local issuer certificate"). Usar explicitamente
# a lista de certificados do pacote certifi evita isso.
_SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


def fetch_latest_version():
    """Retorna (tag_da_ultima_versao, erro). Um dos dois e sempre None."""
    try:
        request = urllib.request.Request(
            LATEST_RELEASE_API, headers={"Accept": "application/vnd.github+json"}
        )
        with urllib.request.urlopen(request, timeout=8, context=_SSL_CONTEXT) as response:
            data = json.loads(response.read().decode("utf-8"))
        return data.get("tag_name"), None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return None, str(exc)


def is_test_build(version: str) -> bool:
    """Versoes que nao sairam do main: nao ha como saber se a publicada e
    mais nova ou mais antiga do que elas."""
    return version == "dev" or version.startswith("teste-")


def local_ip():
    """IP deste computador na rede local, ou None. Pode demorar se nao houver
    rota para a internet; use fora da thread da interface."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            # Em UDP, connect so escolhe a placa de rede; nada e enviado.
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        except OSError:
            pass
    try:
        addresses = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return None
    # 127.* e so desta maquina; 169.254.* e placa sem rede de verdade.
    return next((ip for ip in addresses if not ip.startswith(("127.", "169.254."))), None)


HISTORY_PATH = Path.home() / ".acesso_remoto_historico.json"
MAX_HISTORY = 10


def load_history() -> list:
    try:
        data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(host) for host in data] if isinstance(data, list) else []


def save_history(history: list) -> None:
    try:
        HISTORY_PATH.write_text(json.dumps(history), encoding="utf-8")
    except OSError:
        pass


# ---------- Janela principal ----------

class PermissionDialog(tk.Toplevel):
    """Pergunta se um acesso e permitido; sem resposta no prazo, recusa."""

    SECONDS = 30
    TICK_MS = 200

    def __init__(self, master, ip: str, on_answer, gone: threading.Event):
        super().__init__(master)
        self.title("Pedido de acesso")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self._on_answer = on_answer
        self._gone = gone  # quem pediu desistiu
        self._answered = False
        self._deadline = time.monotonic() + self.SECONDS

        frame = ttk.Frame(self, padding=16)
        frame.pack()
        ttk.Label(
            frame, wraplength=320, justify="left",
            text=f"O computador {ip} quer ver e controlar esta máquina.\n\n"
                 "Permita somente se você sabe quem é.",
        ).pack(anchor="w")
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Permitir", command=lambda: self.answer(True)).pack(side="left")
        self.deny_button = ttk.Button(buttons, command=lambda: self.answer(False))
        self.deny_button.pack(side="right")
        self.protocol("WM_DELETE_WINDOW", lambda: self.answer(False))
        self.lift()
        self._tick()

    def _tick(self) -> None:
        if self._answered:
            return
        remaining = self._deadline - time.monotonic()
        if remaining <= 0 or self._gone.is_set():
            self.answer(False)
            return
        self.deny_button.configure(text=f"Recusar ({math.ceil(remaining)}s)")
        self.after(self.TICK_MS, self._tick)

    def answer(self, allowed: bool) -> None:
        if self._answered:
            return
        self._answered = True
        self.destroy()
        self._on_answer(allowed)


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Acesso Remoto")
        self.root.resizable(False, False)
        self.password = generate_password()
        # Outras threads nao podem mexer no Tk: elas deixam aqui o que a
        # thread da interface deve executar.
        self.ui_queue = queue.Queue()

        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("TkDefaultFont", 14, "bold"))
        style.configure("Subtitle.TLabel", foreground="gray")
        style.configure("Value.TLabel", font=("TkDefaultFont", 11, "bold"))
        style.configure("Footer.TLabel", foreground="gray")

        container = ttk.Frame(self.root, padding=12)
        container.pack(fill="both", expand=True)

        self._build_header(container)
        self._build_host_section(container)
        self._build_client_section(container)

        self.clipboard = ClipboardSync(self.root)
        self.being_accessed = False
        self.share_clipboard_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            container, text="Copiar e colar texto entre os computadores durante o acesso",
            variable=self.share_clipboard_var, command=self._update_share_clipboard,
        ).pack(anchor="w", pady=(0, 8))
        self._build_footer(container)

        self.host_server = Host(
            self.password,
            on_request=self.ask_permission,
            on_session=lambda ip: self.ui_queue.put(lambda: self._show_session(ip)),
            on_clipboard=self.receive_clipboard,
        )
        try:
            self.host_server.start()
        except OSError as exc:
            self.session_var.set("Este computador não pode ser acessado agora.")
            messagebox.showerror(
                "Acesso Remoto",
                f"Não foi possível abrir as portas {DEFAULT_VIDEO_PORT}/{DEFAULT_CONTROL_PORT}. "
                f"O programa já está aberto?\n\n{exc}",
            )
        self._run_ui_queue()
        self._check_clipboard()
        threading.Thread(target=self._watch_ip, daemon=True).start()

    def _watch_ip(self) -> None:
        # O IP muda ao trocar de rede, ou aparece depois de abrir o programa.
        while True:
            ip = local_ip() or "sem rede"
            self.ui_queue.put(lambda ip=ip: self.ip_var.set(ip))
            time.sleep(10)

    def _run_ui_queue(self) -> None:
        self.root.after(50, self._run_ui_queue)
        while True:
            try:
                action = self.ui_queue.get_nowait()
            except queue.Empty:
                return
            action()

    # ----- autorizacao de quem quer acessar este computador -----

    def ask_permission(self, ip: str, gone: threading.Event) -> bool:
        """Chamado pela thread do Host; espera a resposta da pessoa."""
        if not self.ask_first:
            return True
        answer = queue.Queue()
        self.ui_queue.put(lambda: PermissionDialog(self.root, ip, answer.put, gone))
        try:
            return answer.get(timeout=PermissionDialog.SECONDS + 5)
        except queue.Empty:
            return False

    def _update_ask_first(self) -> None:
        self.ask_first = self.ask_first_var.get()

    # ----- copiar e colar com quem esta acessando este computador -----

    def _check_clipboard(self) -> None:
        self.root.after(CHECK_INTERVAL_MS, self._check_clipboard)
        if self.being_accessed and self.share_clipboard_var.get():
            text = self.clipboard.take_new()
            if text is not None:
                self.host_server.send_clipboard(text)

    def receive_clipboard(self, text: str) -> None:
        """Chamado pela thread do Host; espera o texto ser gravado."""
        done = threading.Event()

        def store() -> None:
            if self.share_clipboard_var.get():
                self.clipboard.put(text)
            done.set()

        self.ui_queue.put(store)
        done.wait(2)

    def _update_share_clipboard(self) -> None:
        # O que foi copiado com a opcao desligada continua sendo so daqui.
        self.clipboard.skip_current()

    def _show_session(self, ip) -> None:
        self.being_accessed = bool(ip)
        if ip:
            # O que ja estava copiado antes do acesso nao e enviado.
            self.clipboard.skip_current()
            self.session_var.set(f"ATENÇÃO: {ip} está acessando este computador")
            self.session_label.configure(foreground="#B91C1C")
            self.disconnect_button.configure(state="normal")
        else:
            self.session_var.set("Ninguém está acessando este computador.")
            self.session_label.configure(foreground="gray")
            self.disconnect_button.configure(state="disabled")

    def _build_header(self, parent) -> None:
        header = ttk.Frame(parent)
        header.pack(fill="x", pady=(0, 8))
        ttk.Label(header, text="Acesso Remoto", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            header, text="Para uso na sua rede doméstica", style="Subtitle.TLabel"
        ).pack(anchor="w")

    def _build_host_section(self, parent) -> None:
        frame = ttk.LabelFrame(parent, text="Permitir que me acessem", padding=10)
        frame.pack(fill="x", pady=(0, 10))
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="Seu IP na rede local:").grid(row=0, column=0, sticky="w")
        self.ip_var = tk.StringVar(value="procurando...")
        ttk.Label(frame, textvariable=self.ip_var, style="Value.TLabel").grid(
            row=0, column=1, sticky="w", padx=(6, 6)
        )
        ttk.Button(
            frame, text="Copiar", width=8, command=lambda: self.copy_to_clipboard(self.ip_var.get())
        ).grid(row=0, column=2, sticky="e")

        ttk.Label(frame, text="Senha de acesso:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.password_var = tk.StringVar(value=self.password)
        ttk.Entry(frame, textvariable=self.password_var, width=16, state="readonly").grid(
            row=1, column=1, sticky="w", padx=(6, 6), pady=(6, 0)
        )
        ttk.Button(
            frame, text="Copiar", width=8, command=lambda: self.copy_to_clipboard(self.password)
        ).grid(row=1, column=2, sticky="e", pady=(6, 0))

        ttk.Button(frame, text="Gerar nova senha", command=self.regenerate_password).grid(
            row=2, column=0, columnspan=3, pady=(10, 0), sticky="w"
        )

        ttk.Label(
            frame,
            text="Compartilhe o IP e a senha acima com quem vai te acessar.",
            wraplength=360, justify="left", style="Subtitle.TLabel",
        ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(10, 0))

        # Copia em atributo comum: variaveis do Tk nao podem ser lidas de
        # outras threads.
        self.ask_first = True
        self.ask_first_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            frame, text="Pedir minha autorização a cada acesso",
            variable=self.ask_first_var, command=self._update_ask_first,
        ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(6, 0))

        self.session_var = tk.StringVar(value="Ninguém está acessando este computador.")
        self.session_label = ttk.Label(
            frame, textvariable=self.session_var, foreground="gray", wraplength=260
        )
        self.session_label.grid(row=5, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.disconnect_button = ttk.Button(
            frame, text="Desconectar", state="disabled",
            command=lambda: self.host_server.disconnect(),
        )
        self.disconnect_button.grid(row=5, column=2, sticky="e", pady=(10, 0))

    def copy_to_clipboard(self, value: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(value)

    def regenerate_password(self) -> None:
        self.password = generate_password()
        self.password_var.set(self.password)
        self.host_server.set_password(self.password)

    def _build_client_section(self, parent) -> None:
        self.history = load_history()

        frame = ttk.LabelFrame(parent, text="Acessar outro computador", padding=10)
        frame.pack(fill="x", pady=(0, 10))
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="IP do computador remoto:").grid(row=0, column=0, sticky="w")
        self.remote_ip_var = tk.StringVar()
        self.ip_combo = ttk.Combobox(
            frame, textvariable=self.remote_ip_var, values=self.history, width=18
        )
        self.ip_combo.grid(row=0, column=1, columnspan=2, sticky="w", padx=(6, 0))

        ttk.Label(frame, text="Senha:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.remote_password_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.remote_password_var, width=20).grid(
            row=1, column=1, columnspan=2, sticky="w", padx=(6, 0), pady=(6, 0)
        )

        self.connect_button = ttk.Button(frame, text="Conectar", command=self.connect_to_remote)
        self.connect_button.grid(row=2, column=0, sticky="w", pady=(10, 0))
        ttk.Button(frame, text="Limpar histórico", command=self.clear_history).grid(
            row=2, column=1, columnspan=2, sticky="e", pady=(10, 0)
        )

    def clear_history(self) -> None:
        self.history = []
        save_history(self.history)
        self.ip_combo["values"] = self.history

    def remember_host(self, host: str) -> None:
        if host in self.history:
            self.history.remove(host)
        self.history.insert(0, host)
        self.history = self.history[:MAX_HISTORY]
        save_history(self.history)
        self.ip_combo["values"] = self.history

    def connect_to_remote(self) -> None:
        host = self.remote_ip_var.get().strip()
        password = self.remote_password_var.get().strip()
        if not host or not password:
            messagebox.showerror("Acesso Remoto", "Informe o IP e a senha do computador remoto.")
            return

        self._start_connection(host, password)

    def _start_connection(self, host: str, password: str) -> None:
        self.connect_button.configure(state="disabled", text="Conectando...")
        threading.Thread(target=self._connect_worker, args=(host, password), daemon=True).start()

    def _connect_worker(self, host: str, password: str) -> None:
        socks, error = None, None
        try:
            socks = open_connection(host, password, DEFAULT_VIDEO_PORT, DEFAULT_CONTROL_PORT)
        except ConnectionFailed as exc:
            error = str(exc)
        except Exception as exc:  # sem isto o botao ficaria travado
            error = f"Erro inesperado: {exc}"
        self.ui_queue.put(lambda: self._finish_connection(host, password, socks, error))

    def _finish_connection(self, host: str, password: str, socks, error) -> None:
        self.connect_button.configure(state="normal", text="Conectar")
        if error:
            messagebox.showerror("Acesso Remoto", f"Não foi possível conectar.\n\n{error}")
            return
        ViewerWindow(
            self.root, host, *socks,
            on_lost=lambda: self._connection_lost(host, password),
            share_clipboard=self.share_clipboard_var.get,
        )
        self.remember_host(host)

    def _connection_lost(self, host: str, password: str) -> None:
        if messagebox.askretrycancel(
            "Acesso Remoto", f"A conexão com {host} foi encerrada.\n\nTentar conectar de novo?"
        ):
            self._start_connection(host, password)

    def _build_footer(self, parent) -> None:
        footer = ttk.Frame(parent)
        footer.pack(fill="x", pady=(4, 0))

        ttk.Label(footer, text=f"Versão: {APP_VERSION}", style="Footer.TLabel").pack(side="left")
        ttk.Button(
            footer, text="Verificar atualizações", command=self.check_updates
        ).pack(side="right")

    def check_updates(self) -> None:
        threading.Thread(target=self._check_updates_worker, daemon=True).start()

    def _check_updates_worker(self) -> None:
        latest_tag, error = fetch_latest_version()
        self.ui_queue.put(lambda: self._show_update_result(latest_tag, error))

    def _show_update_result(self, latest_tag, error) -> None:
        if error:
            messagebox.showerror(
                "Verificar atualizações",
                f"Não foi possível verificar agora. Confira sua conexão com a internet.\n\n{error}",
            )
            return
        if not latest_tag or latest_tag == APP_VERSION:
            messagebox.showinfo(
                "Verificar atualizações", f"Você já está com a versão mais recente ({APP_VERSION})."
            )
            return
        if is_test_build(APP_VERSION):
            messagebox.showinfo(
                "Verificar atualizações",
                f"Esta é uma versão de teste ({APP_VERSION}). A versão publicada é {latest_tag}, "
                "e pode ser mais antiga do que esta.",
            )
            return
        if messagebox.askyesno(
            "Atualização disponível",
            f"Há uma versão mais nova disponível: {latest_tag}\nVocê está usando: {APP_VERSION}\n\n"
            "Abrir a página de download?",
        ):
            webbrowser.open(RELEASES_PAGE_URL)

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    App().run()


if __name__ == "__main__":
    main()
