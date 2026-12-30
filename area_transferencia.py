"""Copiar e colar texto entre os dois computadores.

Le e grava a area de transferencia pelo Tk; use so na thread da interface.
"""

import sys
import tkinter as tk

MAX_CLIPBOARD_BYTES = 500_000
CHECK_INTERVAL_MS = 500

if sys.platform.startswith("win"):
    import ctypes

    def _sequence_number():
        """Muda a cada copia; evita abrir a area de transferencia a toa."""
        return ctypes.windll.user32.GetClipboardSequenceNumber() or None
else:
    def _sequence_number():
        return None


def is_valid_text(text) -> bool:
    return (
        isinstance(text, str) and text != ""
        and len(text.encode("utf-8", "replace")) <= MAX_CLIPBOARD_BYTES
    )


class ClipboardSync:
    """Diz quando ha texto novo para enviar, sem devolver ao outro lado o
    que acabou de vir dele."""

    def __init__(self, widget):
        self._widget = widget
        self._last = None
        self._sequence = None

    def _read(self):
        try:
            return self._widget.clipboard_get().replace("\r\n", "\n")
        except (tk.TclError, UnicodeError):
            return None  # vazia, sem texto (ex.: imagem) ou em uso

    def skip_current(self) -> None:
        """Considera o conteudo atual como ja conhecido (nao sera enviado)."""
        self._last = self._read()

    def take_new(self):
        """Retorna o texto copiado desde a ultima vez, ou None."""
        sequence = _sequence_number()
        if sequence is not None and sequence == self._sequence:
            return None
        text = self._read()
        if text is None:
            return None
        self._sequence = sequence
        if text == self._last:
            return None
        self._last = text
        return text if is_valid_text(text) else None

    def put(self, text: str) -> None:
        text = text.replace("\r\n", "\n")
        try:
            self._widget.clipboard_clear()
            self._widget.clipboard_append(text)
        except (tk.TclError, UnicodeError):
            return  # em uso por outro programa
        self._last = text
