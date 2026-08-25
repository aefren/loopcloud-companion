"""Bucle principal de la compañera.

Todo el trabajo de UI Automation ocurre en un unico hilo. Las teclas solo
encolan ordenes, nunca tocan COM directamente: asi se evitan los fallos de
apartamento COM entre hilos, que es el error clasico al automatizar interfaces.

La compañera nunca escribe en Loopcloud: no envia teclas ni clics, no inyecta
codigo y no toca sus archivos. Solo lee la ventana y habla.
"""
from __future__ import annotations

import queue
import time
from dataclasses import dataclass

import keyboard

from .model import LoopcloudWindow
from .speech import Speaker

# Teclas que mueven la seleccion dentro de la lista de sonidos.
NAV_KEYS = ("up", "down", "page up", "page down", "home", "end")

HOTKEYS = {
    "ctrl+shift+i": "info",
    "ctrl+shift+c": "cost",
    "ctrl+shift+p": "playing",
    "ctrl+shift+f": "focus",
    "ctrl+shift+n": "nav",
    "ctrl+shift+e": "status",
    "ctrl+shift+r": "repeat",
    "ctrl+shift+h": "help",
    # Recorrido de los chips de filtro, a los que el tabulador no llega.
    "ctrl+shift+right": "chip_next",
    "ctrl+shift+left": "chip_prev",
    "ctrl+shift+enter": "chip_invoke",
}

HELP_TEXT = (
    "Atajos de la compañera de Loopcloud. "
    "Control mayusculas I, ficha completa del sonido seleccionado. "
    "Control mayusculas C, precio en creditos. "
    "Control mayusculas P, sonido en reproduccion. "
    "Control mayusculas F, elemento con el foco. "
    "Control mayusculas N, barra de navegacion. "
    "Control mayusculas E, estado de la busqueda. "
    "Control mayusculas flecha derecha o izquierda, recorrer los filtros a los "
    "que el tabulador no llega. Control mayusculas intro, activar el filtro. "
    "Control mayusculas R, repetir el ultimo anuncio. "
    "Control mayusculas H, esta ayuda. "
    "Las flechas arriba y abajo anuncian solas el sonido seleccionado, "
    "y el tabulador anuncia el elemento que recibe el foco."
)


@dataclass
class Options:
    poll: float = 0.15        # cada cuanto se mira la seleccion
    debounce: float = 0.12    # espera a que la seleccion se asiente
    announce_focus: bool = True
    verbose: bool = False


class Companion:
    def __init__(self, options: Options | None = None):
        self.opt = options or Options()
        self.speaker = Speaker()
        self.commands: "queue.Queue[str]" = queue.Queue()
        self.window: LoopcloudWindow | None = None
        self._announced_row = None      # ultima fila ya anunciada
        self._pending_row = None        # fila vista, aun sin anunciar
        self._pending_since = 0.0
        self._last_focus = ""
        self._chips = []                # chips de filtro enumerados
        self._chip_index = -1           # foco virtual sobre esos chips

    # ------------------------------------------------------------- utilidades
    def log(self, *args):
        if self.opt.verbose:
            print(*args, flush=True)

    def say(self, text: str):
        if text:
            self.log("[voz]", text)
            self.speaker.say(text)

    def _ensure_window(self) -> bool:
        if self.window is not None and self.window.alive():
            return True
        self.window = LoopcloudWindow.find()
        if self.window is not None:
            self.log(f"Loopcloud encontrado (pid {self.window.pid}, hwnd {self.window.hwnd})")
        return self.window is not None

    def _table_context(self, retries: int = 1):
        """Devuelve (tabla, columnas, imagen, origen) o None si no hay lista.

        Se reintenta una vez: mientras Loopcloud reconstruye la lista, UI
        Automation lanza errores COM pasajeros, y anunciar "no hay lista" en ese
        instante seria mentir sobre lo que hay en pantalla.
        """
        for attempt in range(retries + 1):
            try:
                table = self.window.table()
                if table is not None:
                    columns = self.window.columns(table)
                    if columns:
                        img, origin = self.window.capture()
                        return table, columns, img, origin
            except Exception as exc:
                self.log("[tabla]", repr(exc))
            if attempt < retries:
                time.sleep(0.2)
        return None

    # -------------------------------------------------------------- comandos
    def cmd_info(self):
        context = self._table_context()
        if context is None:
            self.say("No hay lista de sonidos visible")
            return
        table, columns, img, origin = context
        row = self.window.selected_row(table)
        if row is None:
            self.say("Ningun sonido seleccionado")
            return
        info = self.window.read_row(row, img, origin, columns)
        self.say(info.describe(full=True))

    def cmd_cost(self):
        context = self._table_context()
        if context is None:
            self.say("No hay lista de sonidos visible")
            return
        table, columns, img, origin = context
        row = self.window.selected_row(table)
        if row is None:
            self.say("Ningun sonido seleccionado")
            return
        info = self.window.read_row(row, img, origin, columns)
        if info.cost:
            credits = "credito" if info.cost == "1" else "creditos"
            self.say(f"{info.name}. cuesta {info.cost} {credits}")
        else:
            self.say(f"{info.name}. sin precio: puede que ya sea tuyo")

    # ------------------------------------------------- chips de filtro
    def _move_chip(self, step: int):
        """Mueve un foco virtual por los filtros que el tabulador no alcanza."""
        self._chips = self.window.filter_chips()
        if not self._chips:
            self.say("No hay filtros disponibles")
            self._chip_index = -1
            return
        if self._chip_index < 0:
            self._chip_index = 0 if step > 0 else len(self._chips) - 1
        else:
            self._chip_index = (self._chip_index + step) % len(self._chips)
        img, origin = self.window.capture()
        label = self.window.chip_label(self._chips[self._chip_index], img, origin)
        self.say(f"{label}. filtro {self._chip_index + 1} de {len(self._chips)}")

    def cmd_chip_next(self):
        self._move_chip(1)

    def cmd_chip_prev(self):
        self._move_chip(-1)

    def cmd_chip_invoke(self):
        if not self._chips or not 0 <= self._chip_index < len(self._chips):
            self.say("Primero recorre los filtros con control mayusculas flecha")
            return
        chip = self._chips[self._chip_index]
        img, origin = self.window.capture()
        label = self.window.chip_label(chip, img, origin)
        if self.window.invoke(chip):
            self.say(f"{label} activado")
            # Al aplicar un filtro cambia la lista de chips: se vuelve a leer.
            self._chips = []
            self._chip_index = -1
        else:
            self.say(f"No se pudo activar {label}")

    def cmd_playing(self):
        img, origin = self.window.capture()
        text = self.window.transport_text(img, origin)
        self.say(f"Reproduciendo. {text}" if text
                 else "No se pudo leer la barra de reproduccion")

    def cmd_focus(self):
        img, origin = self.window.capture()
        text = self.window.focus_description(img, origin)
        self.say(text or "Sin foco identificable")

    def cmd_nav(self):
        img, origin = self.window.capture()
        text = self.window.nav_text(img, origin)
        self.say(f"Navegacion. {text}" if text
                 else "No se pudo leer la barra de navegacion")

    def cmd_status(self):
        img, origin = self.window.capture()
        text = self.window.status_text(img, origin)
        self.say(text or "Sin informacion de estado")

    def _dispatch(self, command: str):
        if command == "repeat":
            self.speaker.repeat()
            return
        if command == "help":
            self.say(HELP_TEXT)
            return
        if not self._ensure_window():
            self.say("Loopcloud no esta abierto")
            return
        handler = {
            "info": self.cmd_info,
            "cost": self.cmd_cost,
            "playing": self.cmd_playing,
            "focus": self.cmd_focus,
            "nav": self.cmd_nav,
            "status": self.cmd_status,
            "chip_next": self.cmd_chip_next,
            "chip_prev": self.cmd_chip_prev,
            "chip_invoke": self.cmd_chip_invoke,
        }.get(command)
        if handler is None:
            return
        try:
            handler()
        except Exception as exc:
            self.log("[error]", repr(exc))
            self.say("No se pudo leer esa parte de la ventana")

    # ------------------------------------------------ vigilancia de seleccion
    def _poll_selection(self):
        """Anuncia el sonido seleccionado cuando cambia (flechas arriba/abajo)."""
        table = self.window.table()
        if table is None:
            return
        row = self.window.selected_row(table)
        if row is None:
            return
        marker = (row.Name, row.BoundingRectangle.top)
        now = time.monotonic()

        if marker != self._pending_row:
            self._pending_row = marker
            self._pending_since = now
            return
        if marker == self._announced_row:
            return
        if now - self._pending_since < self.opt.debounce:
            return   # el usuario sigue moviendose: esperamos a que se asiente

        columns = self.window.columns(table)
        if not columns:
            return
        img, origin = self.window.capture()
        info = self.window.read_row(row, img, origin, columns, quick=True)
        self._announced_row = marker
        self.say(info.describe())

    def _poll_focus(self):
        """Anuncia el control que recibe el foco al tabular.

        Hace falta capturar la ventana: muchos controles de Loopcloud no tienen
        nombre util y su etiqueta solo existe dibujada (el aspa de un filtro, por
        ejemplo, se llama "TagCloseButton" y el nombre del filtro esta pintado al
        lado). Sin imagen no habria nada que leer.
        """
        try:
            img, origin = self.window.capture()
        except Exception:
            img, origin = None, None
        text = self.window.focus_description(img, origin)
        if not text or text == self._last_focus:
            return
        self._last_focus = text
        self.say(text)

    # ------------------------------------------------------------ teclas
    def _install_hooks(self):
        for combo, command in HOTKEYS.items():
            keyboard.add_hotkey(
                combo, self._on_hotkey, args=(command,), suppress=False,
            )
        for key in NAV_KEYS:
            keyboard.on_press_key(key, self._on_nav_key, suppress=False)
        keyboard.on_press_key("tab", self._on_tab_key, suppress=False)

    def _in_loopcloud(self) -> bool:
        return self.window is not None and self.window.is_foreground()

    def _on_hotkey(self, command: str):
        # Los atajos son globales, pero solo actuan con Loopcloud en primer
        # plano: en cualquier otra aplicacion se ignoran en silencio.
        if command in ("help", "repeat") or self._in_loopcloud():
            self.commands.put(command)

    def _on_nav_key(self, _event):
        if self._in_loopcloud():
            self.commands.put("__selection__")

    def _on_tab_key(self, _event):
        if self.opt.announce_focus and self._in_loopcloud():
            self.commands.put("__focus__")

    # -------------------------------------------------------------- bucle
    def run(self):
        print(f"Compañera de Loopcloud activa (voz: {self.speaker.backend_name})")
        if not self._ensure_window():
            print("Loopcloud no esta abierto todavia; esperando...")
        else:
            print(f"Ventana: {self.window.ctrl.Name}")
        print("Control+Mayus+H para escuchar los atajos. Control+C aqui para salir.")
        self._install_hooks()
        self.say("Compañera de Loopcloud lista")

        while True:
            try:
                command = self.commands.get(timeout=self.opt.poll)
            except queue.Empty:
                command = None

            if not self._ensure_window():
                time.sleep(0.4)
                continue

            try:
                if command == "__selection__":
                    self._pending_row = None      # forzamos relectura inmediata
                elif command == "__focus__":
                    self._poll_focus()
                elif command:
                    self._dispatch(command)

                if self._in_loopcloud():
                    self._poll_selection()
            except Exception as exc:
                self.log("[bucle]", repr(exc))
                self.window = None
                time.sleep(0.3)
