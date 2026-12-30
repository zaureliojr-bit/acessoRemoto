"""Testes de ponta a ponta em 127.0.0.1. Capturam a tela de verdade, mas
mouse e teclado sao substituidos: nada e digitado na maquina."""

import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import host
from common import FRAME_CLIPBOARD, FRAME_IMAGE, recv_frame, recv_json, send_json
from seguranca import AttemptLimiter, create_client_context, generate_password
from visualizador import ConnectionFailed, open_connection


class FakeInput:
    def __init__(self):
        self.log = []
        self.position = None

    def press(self, target):
        self.log.append((target, True))

    def release(self, target):
        self.log.append((target, False))


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(condition, timeout=5) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


class ConnectionTest(unittest.TestCase):
    def setUp(self):
        self.keyboard, self.mouse = FakeInput(), FakeInput()
        for name, fake in (("keyboard", self.keyboard), ("mouse", self.mouse)):
            patcher = mock.patch.object(host, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.sessions = []
        self.allow = True
        self.ports = (free_port(), free_port())
        self.host = host.Host(
            "certa", on_request=lambda ip: self.allow, on_session=self.sessions.append,
            bind="127.0.0.1", video_port=self.ports[0], control_port=self.ports[1],
        )
        self.host.start()
        self.addCleanup(self.host.disconnect)

    def connect(self, password="certa"):
        socks = open_connection("127.0.0.1", password, *self.ports)
        for sock in socks:
            self.addCleanup(sock.close)
        return socks

    def assert_refused(self, text, password="certa"):
        with self.assertRaises(ConnectionFailed) as ctx:
            self.connect(password)
        self.assertIn(text, str(ctx.exception))

    def assert_ended(self, video):
        with self.assertRaises((OSError, EOFError)):
            while recv_frame(video) is not None:
                pass
            raise EOFError

    def test_video_e_controle(self):
        video, control = self.connect()
        kind, data = recv_frame(video)
        self.assertEqual(kind, FRAME_IMAGE)
        self.assertTrue(data.startswith(b"\xff\xd8"))
        self.assertTrue(video.version().startswith("TLS"))
        send_json(control, {"type": "move", "x": 10, "y": 20})
        send_json(control, {"type": "key", "key": "f5", "pressed": True})
        send_json(control, {"type": "key", "key": "f5", "pressed": False})
        f5 = host.SPECIAL_KEYS["f5"]
        self.assertTrue(wait_for(lambda: self.keyboard.log == [(f5, True), (f5, False)]))
        self.assertEqual(self.mouse.position, (10, 20))

    def test_evento_invalido_nao_derruba_controle(self):
        _, control = self.connect()
        control.sendall(b'{"type":"move"}\n[1]\nlixo\n\xff\n{"type":"key","key":5}\n')
        send_json(control, {"type": "key", "key": "a", "pressed": True})
        self.assertTrue(wait_for(lambda: self.keyboard.log == [("a", True)]))

    def test_area_de_transferencia(self):
        received = []
        self.host.on_clipboard = received.append
        video, control = self.connect()
        big = "ação €😀\n" * 30000
        for text in ("", "x" * 500_001, 5, big):  # so o ultimo e valido
            send_json(control, {"type": "clipboard", "text": text})
        self.assertTrue(wait_for(lambda: received))
        self.assertEqual(received, [big])

        self.host.send_clipboard("de lá: ç")
        while True:
            kind, data = recv_frame(video)
            if kind == FRAME_CLIPBOARD:
                break
        self.assertEqual(data.decode("utf-8"), "de lá: ç")

    def test_queda_solta_teclas_e_libera_nova_sessao(self):
        video, control = self.connect()
        send_json(control, {"type": "key", "key": "control", "pressed": True})
        self.assertTrue(wait_for(lambda: self.keyboard.log))
        control.close()
        ctrl = host.SPECIAL_KEYS["control"]
        self.assertTrue(wait_for(lambda: self.keyboard.log == [(ctrl, True), (ctrl, False)]))
        self.assertTrue(wait_for(lambda: self.host._session is None))
        self.assertEqual(self.sessions, ["127.0.0.1", None])
        self.connect()

    def test_bloqueio_por_tentativas(self):
        for _ in range(5):
            self.assert_refused("Senha incorreta", "errada")
        self.assert_refused("Muitas tentativas")  # nem a senha certa entra

    def test_recusado_pela_pessoa(self):
        self.allow = False
        self.assert_refused("não foi autorizado")
        self.assertEqual(self.sessions, [])

    def test_um_acesso_por_vez(self):
        self.connect()
        self.assert_refused("já está sendo acessado")

    def test_trocar_senha_derruba_acesso(self):
        video, _ = self.connect()
        self.host.set_password("nova")
        self.assert_ended(video)
        self.assertTrue(wait_for(lambda: self.host._session is None))
        self.assert_refused("Senha incorreta")
        self.connect("nova")

    def test_desconectar(self):
        video, _ = self.connect()
        self.host.disconnect()
        self.assert_ended(video)

    def test_controle_sem_sessao_e_recusado(self):
        with socket.create_connection(("127.0.0.1", self.ports[1]), timeout=5) as raw:
            with create_client_context().wrap_socket(raw) as sock:
                send_json(sock, {"token": "x"})
                self.assertEqual(recv_json(sock), {"status": "denied"})

    def test_intermediario_nao_consegue_repassar(self):
        """Alguem no meio, com outro certificado, repassa tudo entre os lados."""
        from seguranca import create_server_context

        context, _ = create_server_context()
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)

        def relay():
            conn, _ = listener.accept()
            with context.wrap_socket(conn, server_side=True) as victim:
                raw = socket.create_connection(("127.0.0.1", self.ports[0]), timeout=5)
                with create_client_context().wrap_socket(raw) as real:
                    send_json(victim, recv_json(real))
                    send_json(real, recv_json(victim))
                    send_json(victim, recv_json(real))

        threading.Thread(target=relay, daemon=True).start()
        with self.assertRaises(ConnectionFailed):
            open_connection("127.0.0.1", "certa", listener.getsockname()[1], self.ports[1])
        self.assertEqual(self.sessions, [])

    def test_falso_servidor_nao_e_aceito(self):
        """Um impostor que nao sabe a senha responde 'ok' mesmo assim."""
        from seguranca import create_server_context

        context, _ = create_server_context()
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)

        def impostor():
            conn, _ = listener.accept()
            with context.wrap_socket(conn, server_side=True) as sock:
                send_json(sock, {"salt": "00", "nonce": "x"})
                recv_json(sock)
                send_json(sock, {"status": "ok", "proof": "x", "token": "x"})

        threading.Thread(target=impostor, daemon=True).start()
        with self.assertRaises(ConnectionFailed) as ctx:
            open_connection("127.0.0.1", "certa", listener.getsockname()[1], self.ports[1])
        self.assertIn("identidade", str(ctx.exception))


class SecurityTest(unittest.TestCase):
    def test_bloqueio_expira(self):
        now = [0]
        limiter = AttemptLimiter(2, 60, clock=lambda: now[0])
        self.assertEqual([limiter.try_acquire("a") for _ in range(3)], [True, True, False])
        self.assertTrue(limiter.try_acquire("b"))
        now[0] = 61
        self.assertTrue(limiter.try_acquire("a"))

    def test_senha_sem_caracteres_ambiguos(self):
        password = generate_password(500)
        self.assertFalse(set(password) & set("0o1il"))

    def test_origem_do_monitor(self):
        fake = FakeInput()
        with mock.patch.object(host, "mouse", fake):
            host.InputApplier((1920, -100)).apply({"type": "move", "x": 5, "y": 5})
        self.assertEqual(fake.position, (1925, -95))


if __name__ == "__main__":
    unittest.main()
