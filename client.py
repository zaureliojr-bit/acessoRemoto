"""Cliente de acesso remoto por linha de comando: controla outra maquina.

Uso:
    python client.py 192.168.0.42 --password "minha-senha"
"""

import argparse
import sys
import tkinter as tk

from common import DEFAULT_CONTROL_PORT, DEFAULT_VIDEO_PORT
from visualizador import ConnectionFailed, ViewerWindow, open_connection


def main() -> None:
    parser = argparse.ArgumentParser(description="Cliente de acesso remoto (rede domestica)")
    parser.add_argument("host", help="IP ou hostname da maquina remota na rede local")
    parser.add_argument("--password", required=True)
    parser.add_argument("--video-port", type=int, default=DEFAULT_VIDEO_PORT)
    parser.add_argument("--control-port", type=int, default=DEFAULT_CONTROL_PORT)
    parser.add_argument("--no-clipboard", action="store_true", help="nao copiar/colar entre as maquinas")
    args = parser.parse_args()

    print("Conectando (pode ser preciso autorizar no outro computador)...")
    try:
        socks = open_connection(args.host, args.password, args.video_port, args.control_port)
    except ConnectionFailed as exc:
        sys.exit(f"Nao foi possivel conectar: {exc}")

    root = tk.Tk()
    root.withdraw()
    viewer = ViewerWindow(
        root, args.host, *socks, on_lost=lambda: print("Conexao encerrada."),
        share_clipboard=lambda: not args.no_clipboard,
    )
    root.wait_window(viewer)


if __name__ == "__main__":
    main()
