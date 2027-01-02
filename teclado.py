"""Traduz eventos de teclado do Tkinter para os nomes de tecla do protocolo.

Usado por app.py e client.py (lado que controla a outra maquina).
"""

KEYSYM_MAP = {
    "return": "enter", "escape": "esc", "prior": "page_up", "next": "page_down",
    "iso_left_tab": "tab",
    "shift_l": "shift", "shift_r": "shift",
    "control_l": "control", "control_r": "control",
    "alt_l": "alt", "alt_r": "alt",
    "print": "print_screen", "app": "menu",
}

PASSTHROUGH_KEYSYMS = {
    "enter", "up", "down", "left", "right", "space", "tab", "backspace",
    "delete", "insert", "home", "end", "page_up", "page_down", "caps_lock",
    "menu", "pause", "num_lock", "scroll_lock",
    *(f"f{n}" for n in range(1, 13)),
}

# Com Ctrl pressionado o Tk pode nao informar o caractere, so o nome da tecla.
PUNCTUATION_KEYSYMS = {
    "plus": "+", "minus": "-", "equal": "=", "comma": ",", "period": ".",
    "slash": "/", "backslash": "\\", "semicolon": ";",
    "bracketleft": "[", "bracketright": "]",
}


def translate_key(keysym: str, char: str):
    """Retorna o nome da tecla no protocolo, ou None se nao for suportada."""
    name = keysym.lower()
    if name.startswith("kp_"):
        # Teclado numerico: digitos/operadores chegam como caractere; Enter e
        # setas (Num Lock desligado) equivalem as teclas comuns.
        name = name[3:]
    name = KEYSYM_MAP.get(name, name)
    if name in PASSTHROUGH_KEYSYMS or name in KEYSYM_MAP.values():
        return name
    if len(char) == 1 and char.isprintable():
        return char
    # Em atalhos como Ctrl+C o caractere e de controle ("\x03"). Usa a letra
    # da tecla, sempre minuscula: o Shift, se houver, ja foi enviado a parte.
    if len(name) == 1:
        return name
    return PUNCTUATION_KEYSYMS.get(name)


class KeyForwarder:
    """Envia teclas pressionadas/soltas, garantindo que toda tecla
    pressionada na maquina remota seja solta depois.

    Ao soltar uma tecla o Tk pode nao informar o caractere (ou informar
    outro, se o Shift foi solto antes), por isso o nome enviado ao
    pressionar e guardado e reutilizado ao soltar.
    """

    def __init__(self, send_event):
        self._send_event = send_event
        self._held = {}  # keycode, ou ("capturada", nome) -> nome enviado

    def _send(self, key: str, pressed: bool) -> None:
        self._send_event({"type": "key", "key": key, "pressed": pressed})

    def press(self, event) -> None:
        key = translate_key(event.keysym, event.char)
        if key is None:
            return
        if key == event.char and self._altgr_held():
            # No Windows, AltGr chega como Ctrl+Alt. Um caractere imprimivel
            # com os dois pressionados ja e o resultado do AltGr (ex.: "/");
            # com eles pressionados a outra maquina leria um atalho.
            self._release_named("alt", "control")
        previous = self._held.get(event.keycode)
        if previous is not None and previous != key:
            self._send(previous, False)
        self._held[event.keycode] = key
        self._send(key, True)

    def release(self, event) -> None:
        # Sem registro do pressionar (ex.: Tab enviado pelo AltTabRedirector),
        # traduz a tecla normalmente.
        key = self._held.pop(event.keycode, None)
        if key is None:
            key = translate_key(event.keysym, event.char)
            if key == "print_screen":
                # O Windows so avisa os programas quando ela e solta.
                self._send(key, True)
        if key is not None:
            self._send(key, False)

    def _altgr_held(self) -> bool:
        # So o Alt direito chega a janela; o esquerdo e capturado antes, e
        # com ele Ctrl+Alt+1, por exemplo, continua sendo um atalho.
        names = {name for code, name in self._held.items() if not isinstance(code, tuple)}
        return {"control", "alt"} <= names

    def _release_named(self, *names) -> None:
        # Alt antes de Ctrl: soltar o Alt sozinho abriria o menu do programa.
        for name in names:
            for code in [c for c, held in self._held.items() if held == name]:
                del self._held[code]
                self._send(name, False)

    def send_captured(self, key: str, pressed: bool) -> None:
        """Envia uma tecla capturada antes de chegar a janela (ver
        AltTabRedirector), lembrando dela para release_all."""
        if pressed:
            self._held["capturada", key] = key
        else:
            self._held.pop(("capturada", key), None)
        self._send(key, pressed)

    def is_captured(self, key: str) -> bool:
        return ("capturada", key) in self._held

    def release_all(self) -> None:
        """Solta tudo; usado quando a janela perde o foco ou e fechada,
        pois o soltar dessas teclas nao chegaria mais a ela."""
        held, self._held = self._held, {}
        for key in held.values():
            self._send(key, False)
