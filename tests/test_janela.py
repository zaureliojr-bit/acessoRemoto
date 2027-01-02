"""Aperta teclas de verdade na janela remota e confere o que seria enviado.

So roda no GitHub Actions (ou com TESTE_JANELA=1): digita na maquina."""

import faulthandler
import json
import os
import socket
import sys
import time
import tkinter as tk
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pynput.keyboard import Controller, Key, KeyCode
from pynput.mouse import Controller as MouseController

from visualizador import ViewerWindow

WINDOWS = sys.platform.startswith("win")


@unittest.skipUnless(os.environ.get("TESTE_JANELA"), "defina TESTE_JANELA=1")
class WindowTest(unittest.TestCase):
    def setUp(self):
        # Se algo prender a janela, mostra onde e encerra em vez de esperar.
        faulthandler.dump_traceback_later(40, exit=True)
        self.addCleanup(faulthandler.cancel_dump_traceback_later)
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.peers = []
        socks = []
        for _ in range(2):
            ours, peer = socket.socketpair()
            socks.append(ours)
            peer.setblocking(False)
            self.addCleanup(peer.close)
            self.peers.append(peer)
        self.window = ViewerWindow(self.root, "teste", *socks, share_clipboard=lambda: False)
        self.addCleanup(self.window.on_close)
        self.window.geometry("400x300+100+100")
        self.keyboard = Controller()
        self.pump(0.6)
        self.window.focus_force()
        self.pump(0.3)
        self.read()

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.root.update()
            time.sleep(0.005)

    def read(self):
        try:
            data = self.peers[1].recv(65536)
        except BlockingIOError:
            return []
        events = [json.loads(line) for line in data.splitlines()]
        return [e for e in events if e["type"] != "move"]

    def type(self, *keys):
        """Segura as teclas em ordem, solta na ordem inversa."""
        for key in keys:
            self.keyboard.press(key)
            self.pump(0.05)
        for key in reversed(keys):
            self.keyboard.release(key)
            self.pump(0.05)
        self.pump(0.2)
        return [(e["key"], e["pressed"]) for e in self.read()]

    def assert_typed(self, sent, *names):
        self.assertEqual([k for k, down in sent if down], list(names))
        self.assertEqual(sorted(k for k, down in sent if not down), sorted(names))

    def test_teclas_comuns_e_atalho(self):
        self.assert_typed(self.type("a"), "a")
        self.assert_typed(self.type(Key.f5), "f5")
        self.assert_typed(self.type(Key.insert), "insert")
        self.assert_typed(self.type(Key.ctrl_l, "c"), "control", "c")

    def test_rolagem(self):
        mouse = MouseController()
        mouse.position = (self.window.winfo_rootx() + 150, self.window.winfo_rooty() + 150)
        self.pump(0.2)
        mouse.scroll(0, 1)
        self.pump(0.2)
        mouse.scroll(0, -1)
        self.pump(0.3)
        self.assertEqual([e["dy"] for e in self.read() if e["type"] == "scroll"], [1, -1])

    @unittest.skipUnless(WINDOWS, "captura de teclas so existe no Windows")
    def test_teclas_do_windows_vao_para_o_remoto(self):
        for keys, names in (
            ((Key.alt_l, Key.f4), ("alt", "f4")),
            ((Key.alt_l, Key.tab), ("alt", "tab")),
            ((Key.alt_l, Key.space), ("alt", "space")),
            ((Key.alt_l, "f"), ("alt", "f")),
            ((Key.alt_l,), ("alt",)),
            ((Key.cmd,), ("super",)),
            ((Key.print_screen,), ("print_screen",)),
        ):
            with self.subTest(names=names):
                print(names, file=sys.stderr, flush=True)
                self.assert_typed(self.type(*keys), *names)
                self.assertFalse(self.window._closed)
                # A janela segue recebendo teclas: nenhum menu abriu.
                self.assert_typed(self.type("a"), "a")

    @unittest.skipUnless(WINDOWS, "AltGr chega como Ctrl+Alt so no Windows")
    def test_altgr_no_teclado_abnt2(self):
        import ctypes

        user32 = ctypes.windll.user32
        user32.GetKeyboardLayout.restype = ctypes.c_void_p
        user32.LoadKeyboardLayoutW.restype = ctypes.c_void_p
        user32.ActivateKeyboardLayout.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        before = user32.GetKeyboardLayout(0)
        self.assertTrue(user32.LoadKeyboardLayoutW("00010416", 1))
        self.addCleanup(user32.ActivateKeyboardLayout, before, 0)
        self.pump(0.3)
        sent = self.type(Key.ctrl_l, Key.alt_gr, KeyCode.from_vk(0x51))  # AltGr+Q = "/"
        self.assertIn(("/", True), sent)
        before_slash = sent[:sent.index(("/", True))]
        for name in ("control", "alt"):
            last = [down for key, down in before_slash if key == name][-1:]
            self.assertEqual(last, [False], sent)


if __name__ == "__main__":
    unittest.main()
