"""Testes da traducao de teclado. Uso: python -m unittest discover -s tests"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from teclado import KeyForwarder, translate_key


def ev(keycode, keysym, char=""):
    return SimpleNamespace(keycode=keycode, keysym=keysym, char=char)


class TranslateKeyTest(unittest.TestCase):
    def test_teclas(self):
        for keysym, char, expected in [
            ("a", "a", "a"), ("A", "A", "A"), ("ccedilla", "ç", "ç"),
            ("c", "\x03", "c"), ("C", "\x03", "c"), ("plus", "", "+"),
            ("Return", "\r", "enter"), ("KP_Enter", "\r", "enter"),
            ("KP_5", "5", "5"), ("KP_Add", "+", "+"), ("KP_Left", "", "left"),
            ("KP_Prior", "", "page_up"), ("Insert", "", "insert"),
            ("F5", "", "f5"), ("F12", "", "f12"), ("Control_L", "", "control"),
            ("dead_acute", "", None), ("XF86AudioPlay", "", None),
        ]:
            with self.subTest(keysym=keysym, char=char):
                self.assertEqual(translate_key(keysym, char), expected)


class KeyForwarderTest(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.keys = KeyForwarder(lambda e: self.sent.append((e["key"], e["pressed"])))

    def test_solta_mesmo_sem_caractere(self):
        self.keys.press(ev(38, "ccedilla", "ç"))
        self.keys.release(ev(38, "ccedilla"))
        self.assertEqual(self.sent, [("ç", True), ("ç", False)])

    def test_shift_solto_antes_da_letra(self):
        self.keys.press(ev(50, "Shift_L"))
        self.keys.press(ev(38, "A", "A"))
        self.keys.release(ev(50, "Shift_L"))
        self.keys.release(ev(38, "a"))
        self.assertEqual(self.sent[-1], ("A", False))

    def test_perda_de_foco_solta_tudo_uma_vez(self):
        self.keys.press(ev(37, "Control_L"))
        self.keys.press(ev(54, "c", "\x03"))
        self.keys.release_all()
        self.keys.release_all()
        self.assertEqual(self.sent[2:], [("control", False), ("c", False)])

    def test_tab_do_redirecionador_e_solto(self):
        self.keys.release(ev(9, "Tab", "\t"))
        self.assertEqual(self.sent, [("tab", False)])


if __name__ == "__main__":
    unittest.main()
