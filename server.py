"""Servidor de acesso remoto sem interface: roda na maquina a ser controlada.

Nao pede autorizacao a cada acesso (nao ha quem responder): quem tiver a
senha entra. Por isso, escolha uma senha forte.

Uso:
    python server.py --password "minha-senha"
"""

import argparse
import time

from common import DEFAULT_CONTROL_PORT, DEFAULT_VIDEO_PORT
from host import Host


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor de acesso remoto (rede domestica)")
    parser.add_argument("--password", required=True, help="Senha de acesso")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--video-port", type=int, default=DEFAULT_VIDEO_PORT)
    parser.add_argument("--control-port", type=int, default=DEFAULT_CONTROL_PORT)
    parser.add_argument("--monitor", type=int, default=1, help="indice do monitor (mss); 1 = principal")
    parser.add_argument("--quality", type=int, default=60, help="qualidade JPEG (1-100)")
    parser.add_argument("--fps", type=int, default=15)
    args = parser.parse_args()

    Host(
        args.password,
        on_session=lambda ip: print(f"Acesso iniciado por {ip}" if ip else "Acesso encerrado"),
        monitor=args.monitor, quality=args.quality, fps=args.fps, bind=args.host,
        video_port=args.video_port, control_port=args.control_port,
    ).start()
    print(f"Servidor ouvindo em {args.host}:{args.video_port} (video) e {args.control_port} (controle)")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Encerrando servidor...")


if __name__ == "__main__":
    main()
