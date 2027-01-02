"""Testes da traducao de teclado. Uso: python -m unittest discover -s tests"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from teclado import KeyForwarder, translate_key
from visualizador import AltTabRedirector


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
            ("F5", "", "f5"), ("F12", "", "f12"), ("Print", "", "print_screen"),
            ("App", "", "menu"), ("Menu", "", "menu"), ("Pause", "\x13", "pause"),
            ("Num_Lock", "", "num_lock"), ("Control_L", "", "control"),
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

    def test_altgr_envia_so_o_caractere(self):
        self.keys.press(ev(17, "Control_L"))
        self.keys.press(ev(18, "Alt_R"))
        self.keys.press(ev(81, "slash", "/"))
        self.assertEqual(
            self.sent[2:], [("alt", False), ("control", False), ("/", True)]
        )

    def test_ctrl_alt_letra_continua_atalho(self):
        self.keys.press(ev(17, "Control_L"))
        self.keys.press(ev(18, "Alt_L"))
        self.keys.press(ev(84, "t", "\x14"))
        self.assertEqual(self.sent, [("control", True), ("alt", True), ("t", True)])

    def test_tab_do_redirecionador_e_solto(self):
        self.keys.release(ev(9, "Tab", "\t"))
        self.assertEqual(self.sent, [("tab", False)])



class RedirectorTest(unittest.TestCase):
    TAB, F4, WIN, LALT = 0x09, 0x73, 0x5B, 0xA4

    def setUp(self):
        self.sent = []
        self.keys = KeyForwarder(lambda e: self.sent.append((e["key"], e["pressed"])))
        AltTabRedirector._active_keys = self.keys
        self.addCleanup(setattr, AltTabRedirector, "_active_keys", None)

    def test_tecla_windows_solta_ao_perder_foco(self):
        self.assertTrue(AltTabRedirector.redirect(self.WIN, True, False))
        self.keys.release_all()
        self.assertEqual(self.sent, [("super", True), ("super", False)])

    def test_alt_f4_e_alt_tab(self):
        for vk, name in ((self.F4, "f4"), (self.TAB, "tab")):
            self.sent.clear()
            self.assertFalse(AltTabRedirector.redirect(vk, True, False))  # sem Alt
            self.assertTrue(AltTabRedirector.redirect(vk, True, True))
            self.assertTrue(AltTabRedirector.redirect(vk, False, False))  # Alt solto antes
            self.assertEqual(self.sent, [(name, True), (name, False)])
            self.keys.release_all()
            self.assertEqual(len(self.sent), 2)

    def test_alt_esquerdo_nunca_chega_sozinho_ao_windows(self):
        self.assertTrue(AltTabRedirector.redirect(self.LALT, True, False))
        self.assertTrue(AltTabRedirector.redirect(self.LALT, False, False))
        self.assertEqual(self.sent, [("alt", True), ("alt", False)])

    def test_print_screen(self):
        self.assertTrue(AltTabRedirector.redirect(0x2C, True, False))
        self.assertTrue(AltTabRedirector.redirect(0x2C, False, False))
        self.assertEqual(self.sent, [("print_screen", True), ("print_screen", False)])

    def test_solta_o_que_foi_apertado_antes_do_foco(self):
        for vk in (self.LALT, self.WIN):
            self.assertFalse(AltTabRedirector.redirect(vk, False, False))

    def test_ctrl_alt_esquerdo_numero_continua_atalho(self):
        self.keys.press(ev(17, "Control_L"))
        AltTabRedirector.redirect(self.LALT, True, False)
        self.keys.press(ev(49, "1", "1"))
        self.assertEqual(self.sent, [("control", True), ("alt", True), ("1", True)])

    def test_sem_janela_ativa_nao_captura(self):
        AltTabRedirector._active_keys = None
        self.assertFalse(AltTabRedirector.redirect(self.WIN, True, False))


if __name__ == "__main__":
    unittest.main()
