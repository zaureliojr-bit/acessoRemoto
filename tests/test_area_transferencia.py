"""Usa a area de transferencia real; no fim, devolve o texto que havia."""

import sys
import tkinter as tk
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from area_transferencia import MAX_CLIPBOARD_BYTES, ClipboardSync


class ClipboardSyncTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        try:
            before = self.root.clipboard_get()
        except tk.TclError:
            before = ""
        self.addCleanup(self.copy, before)
        self.sync = ClipboardSync(self.root)

    def copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()

    def test_envia_cada_copia_uma_vez(self):
        self.copy("olá, ação\nlinha 2")
        self.assertEqual(self.sync.take_new(), "olá, ação\nlinha 2")
        self.assertIsNone(self.sync.take_new())
        self.copy("outro")
        self.assertEqual(self.sync.take_new(), "outro")

    def test_nao_devolve_o_que_recebeu(self):
        self.sync.put("do outro\r\ncomputador")
        self.root.update()
        self.assertEqual(self.root.clipboard_get(), "do outro\ncomputador")
        self.assertIsNone(self.sync.take_new())

    def test_conteudo_anterior_nao_e_enviado(self):
        self.copy("segredo")
        self.sync.skip_current()
        self.assertIsNone(self.sync.take_new())

    def test_vazia_ou_grande_demais(self):
        self.root.clipboard_clear()
        self.root.update()
        self.assertIsNone(self.sync.take_new())
        self.copy("x" * (MAX_CLIPBOARD_BYTES + 1))
        self.assertIsNone(self.sync.take_new())


if __name__ == "__main__":
    unittest.main()
