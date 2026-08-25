"""Modelo accesible de la ventana de Loopcloud.

La estrategia es hibrida y se apoya en lo que cada capa hace bien:

  * UI Automation aporta la ESTRUCTURA fiable: que control tiene el foco, que
    fila esta seleccionada, donde cae cada celda y como se llaman las columnas.
    JUCE 7 expone todo eso aunque los textos vengan vacios.
  * El OCR aporta el TEXTO que Loopcloud dibuja a mano, recortado justo por los
    rectangulos que UIA nos da. Recortar por celda es lo que hace fiable el OCR:
    nunca leemos la pantalla entera a ciegas.

Loopcloud no se modifica en ningun momento: solo se le lee.
"""
from __future__ import annotations

import ctypes
import difflib
import re
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Optional

import uiautomation as auto
import win32gui
import win32process

from .ocr import capture_window, read, read_words, read_tiled

PROCESS_NAMES = ("Loopcloud.exe",)

# Vocabulario de etiquetas frecuentes de Loopcloud. Sirve para corregir los
# tropiezos tipicos del OCR sobre los chips pequenos ("I-oops" -> "Loops").
LEXICON = [
    "Loops", "One Shots", "WAV", "MIDI",
    "Hi Hat", "Closed Hi Hat", "Open Hi Hat", "Kick", "Snare", "Clap", "Tom",
    "Cymbal", "Ride", "Crash", "Shaker", "Rim", "Percussion", "Drum", "Bass",
    "Sub Bass", "Synth", "Pad", "Lead", "Pluck", "Arp", "Chord", "Stab",
    "Vocal", "Guitar", "Keyboard", "Mallet", "String", "Effects", "Mixed",
    "Wind and Brass", "Riser", "Impact", "Sweep", "Atmosphere", "Texture",
    "Techno", "Melodic Techno", "Industrial Techno", "Progressive House",
    "House", "Deep House", "Tech House", "Breaks", "Downtempo", "Ambient",
    "Drum and Bass", "Dubstep", "Trance", "Hip Hop", "Trap", "Pop", "Rock",
]

# Etiquetas de formato/uso, no de timbre: no sirven como "tipo de sonido".
_FORMAT_TAGS = {"Loops", "One Shots", "WAV", "MIDI"}

# Confusiones concretas del OCR sobre los chips, que la similitud no atrapa.
ALIASES = {
    "i-oops": "Loops", "lcops": "Loops", "l-oops": "Loops", "1-oops": "Loops",
    "unorgrnd sounds": "UNDRGRND Sounds",
    "looprnasters": "Loopmasters",
    "closec hi hal": "Closed Hi Hat", "closed hi hal": "Closed Hi Hat",
    "h hat": "Hi Hat", "ndustrial techno": "Industrial Techno",
    "midl": "MIDI", "mid1": "MIDI", "wav": "WAV",
}

_KEY_RE = re.compile(r"^[A-G](#|b)?\s*(maj|min|major|minor|m)?$", re.IGNORECASE)

# Loopcloud sí publica el precio, pero en la descripcion emergente del boton de
# compra de cada fila ("Purchase item for 2 points"), no en su nombre. Es un
# dato exacto: no hace falta OCR para el coste.
_COST_RE = re.compile(r"purchase item for\s+(\d+)\s+point", re.IGNORECASE)

# Nombres internos de JUCE que no dicen nada al escucharlos.
FRIENDLY_NAMES = {
    "TagCloseButton": "quitar filtro",
    "AuditionMasterBuyButton": "comprar",
    "view_button": "ajustes de columnas",
    "Menu Search": "menu de busqueda",
    "Favourite Button": "favorito",
    "Add New Track Button": "editor multipista",
    "MidiKeyboardButton": "tecla del piano",
}


_LEXICON_BY_LOWER = {term.lower(): term for term in LEXICON}


def _plural_credits(count: str) -> str:
    return f"{count} credito" if count == "1" else f"{count} creditos"


def _fix(text: str, cutoff: float = 0.85) -> str:
    """Corrige un termino contra el vocabulario; si no se parece a nada, lo deja.

    El corte es deliberadamente alto: con un umbral laxo, nombres de sello como
    "Industrial Strength" acaban convertidos en la etiqueta "Industrial Techno".
    Las confusiones reales del OCR se resuelven en ALIASES, no bajando el corte.
    """
    text = text.strip(" .,:;|")
    if not text:
        return ""
    alias = ALIASES.get(text.lower())
    if alias:
        return alias
    # Coincidencia exacta salvo mayusculas: el OCR lee "pad" donde pone "Pad".
    canonical = _LEXICON_BY_LOWER.get(text.lower())
    if canonical:
        return canonical
    match = difflib.get_close_matches(text, LEXICON, n=1, cutoff=cutoff)
    return match[0] if match else text


@dataclass
class SampleInfo:
    """Lo que sabemos de una fila de resultados."""

    row_id: str = ""
    name: str = ""
    tags: list = field(default_factory=list)
    bpm: str = ""
    key: str = ""
    cost: str = ""          # precio en creditos, tal y como lo publica Loopcloud

    @property
    def kind(self) -> str:
        """Tipo de sonido: la primera etiqueta de timbre reconocida."""
        for tag in self.tags:
            if tag in LEXICON and tag not in _FORMAT_TAGS:
                return tag
        return ""

    def describe(self, full: bool = False) -> str:
        """Frase corta para el anuncio automatico, o ficha completa con `full`."""
        if not self.name and not self.tags:
            return "Fila sin informacion legible"
        parts = [self.name or "sin nombre"]
        if full:
            if self.tags:
                parts.append(", ".join(self.tags))
            if self.bpm:
                parts.append(f"{self.bpm} pulsos por minuto")
            if self.key:
                parts.append(f"tono {self.key}")
            if self.cost:
                parts.append(f"cuesta {_plural_credits(self.cost)}")
        else:
            head = [t for t in self.tags[:3] if t]
            if head:
                parts.append(", ".join(head))
            if self.bpm:
                parts.append(f"{self.bpm} pulsos")
            if self.key:
                parts.append(self.key)
        return ". ".join(p for p in parts if p)


class LoopcloudWindow:
    """Envoltorio de solo lectura sobre la ventana de Loopcloud."""

    def __init__(self, control: auto.Control):
        self.ctrl = control
        self.hwnd = control.NativeWindowHandle
        self.pid = control.ProcessId
        self._layout_key = None
        self._nav_rect = None
        self._transport_rect = None
        self._status_rect = None

    # ---------------------------------------------------------------- busqueda
    @classmethod
    def find(cls) -> Optional["LoopcloudWindow"]:
        for win in auto.GetRootControl().GetChildren():
            try:
                if win.ControlTypeName != "WindowControl" or not win.Name:
                    continue
                hwnd = win.NativeWindowHandle
                if not hwnd:
                    continue
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if _process_name(pid) in PROCESS_NAMES:
                    return cls(win)
            except Exception:
                continue
        return None

    def alive(self) -> bool:
        return bool(self.hwnd) and bool(win32gui.IsWindow(self.hwnd))

    def is_foreground(self) -> bool:
        return win32gui.GetForegroundWindow() == self.hwnd

    # ---------------------------------------------------------------- captura
    def capture(self):
        return capture_window(self.hwnd)

    def crop(self, img, origin, rect):
        ox, oy = origin
        box = (rect.left - ox, rect.top - oy, rect.right - ox, rect.bottom - oy)
        if box[2] <= box[0] or box[3] <= box[1]:
            return None
        return img.crop(box)

    # ----------------------------------------------------------------- tabla
    def table(self):
        table = self.ctrl.TableControl(searchDepth=14)
        return table if table.Exists(0, 0) else None

    @staticmethod
    def columns(table):
        header = table.HeaderControl(searchDepth=2)
        if not header.Exists(0, 0):
            return []
        return [(h.Name, h.BoundingRectangle.left, h.BoundingRectangle.right)
                for h in header.GetChildren() if h.Name]

    @staticmethod
    def _column_of(rect, columns):
        best, overlap = None, 0
        for name, left, right in columns:
            width = max(0, min(rect.right, right) - max(rect.left, left))
            if width > overlap:
                overlap, best = width, name
        return best

    @staticmethod
    def visible_rows(table):
        bounds = table.BoundingRectangle
        rows = []
        for row in table.GetChildren():
            if row.ControlTypeName != "ListItemControl":
                continue
            rect = row.BoundingRectangle
            if rect.top >= bounds.top - 2 and rect.bottom <= bounds.bottom + 2:
                rows.append(row)
        return rows

    @staticmethod
    def selected_row(table):
        for row in table.GetChildren():
            if row.ControlTypeName != "ListItemControl":
                continue
            try:
                if row.GetSelectionItemPattern().IsSelected:
                    return row
            except Exception:
                continue
        return None

    def read_row(self, row, img, origin, columns, quick: bool = False) -> SampleInfo:
        """Lee una fila. Con `quick` solo el nombre: un unico OCR, para que el
        anuncio automatico al moverse con las flechas salga sin retardo."""
        info = SampleInfo(row_id=row.Name or "")
        children = row.GetChildren()
        inner = (children[0]
                 if children and children[0].ControlTypeName == "ListItemControl"
                 else row)

        cells = {}
        for cell in inner.GetChildren():
            column = self._column_of(cell.BoundingRectangle, columns)
            if column and column not in cells:
                cells[column] = cell

        name_cell = cells.get("NAME")
        if name_cell is not None:
            subs = [c for c in name_cell.GetChildren()
                    if c.ControlTypeName == "CustomControl"]
            if subs:
                crop = self.crop(img, origin, subs[0].BoundingRectangle)
                if crop is not None:
                    info.name = read(crop, drop_underscores=True)
            if quick:
                return info
            for button in name_cell.GetChildren():
                if button.ControlTypeName != "ButtonControl":
                    continue
                crop = self.crop(img, origin, button.BoundingRectangle)
                if crop is None:
                    continue
                tag = _fix(read(crop))
                if tag:
                    info.tags.append(tag)

        info.cost = self._row_cost(inner)

        for column, attribute in (("BPM", "bpm"), ("KEY", "key")):
            cell = cells.get(column)
            if cell is None:
                continue
            crop = self.crop(img, origin, cell.BoundingRectangle)
            if crop is None:
                continue
            value = read(crop).strip(" .,-")
            if column == "BPM":
                value = value if value.replace(".", "").isdigit() else ""
            elif value and not _KEY_RE.match(value):
                value = ""
            setattr(info, attribute, value)
        return info

    @staticmethod
    def _row_cost(row) -> str:
        """Precio en creditos de una fila, leido de la descripcion emergente.

        Loopcloud rotula el boton de compra con "Purchase item for N points";
        el nombre visible solo dice "AuditionMasterBuyButton", que no informa.
        """
        for node in _walk(row, max_depth=5):
            try:
                if node.ControlTypeName != "ButtonControl":
                    continue
                help_text = node.GetPropertyValue(30013) or ""
            except Exception:
                continue
            found = _COST_RE.search(help_text)
            if found:
                return found.group(1)
        return ""

    # ------------------------------------------------- zonas fijas de la GUI
    def _layout(self):
        """Localiza barra de navegacion, transporte y estado. Se cachea por tamano."""
        rect = self.ctrl.BoundingRectangle
        key = (rect.left, rect.top, rect.right, rect.bottom)
        if key == self._layout_key:
            return
        self._layout_key = key
        self._nav_rect = None
        self._transport_rect = None
        widest_top = widest_bottom = 0
        for node in _walk(self.ctrl, max_depth=4):
            try:
                if node.ControlTypeName != "CustomControl":
                    continue
                r = node.BoundingRectangle
            except Exception:
                continue
            width, height = r.right - r.left, r.bottom - r.top
            # El limite de alto descarta los contenedores que envuelven media
            # ventana y deja solo la franja de barra que buscamos.
            if (r.top < rect.top + 80 and width > 800
                    and 18 < height < 60 and width > widest_top):
                widest_top, self._nav_rect = width, r
            if (r.top > rect.bottom - 120 and width > 300
                    and 18 < height < 90 and width > widest_bottom):
                widest_bottom, self._transport_rect = width, r
        self._status_rect = auto.Rect(rect.left, rect.bottom - 34,
                                      rect.left + 700, rect.bottom - 4)

    def nav_text(self, img, origin) -> str:
        self._layout()
        if self._nav_rect is None:
            return ""
        crop = self.crop(img, origin, self._nav_rect)
        return _drop_icon_letters(read(crop)) if crop is not None else ""

    def transport_text(self, img, origin) -> str:
        """Texto de la barra inferior: el sonido que se esta escuchando."""
        self._layout()
        if self._transport_rect is None:
            return ""
        crop = self.crop(img, origin, self._transport_rect)
        if crop is None:
            return ""
        return _tidy_transport(read(crop, drop_underscores=True))

    def status_text(self, img, origin) -> str:
        self._layout()
        if self._status_rect is None:
            return ""
        crop = self.crop(img, origin, self._status_rect)
        return read(crop) if crop is not None else ""

    # ------------------------------------------------ chips de filtro
    def filter_chips(self):
        """Chips de filtro bajo el buscador (Bass, Drum, Intro Packs...).

        Loopcloud los deja fuera de su orden de tabulacion, asi que el
        tabulador nunca llega a ellos. Sin embargo son botones normales de
        UI Automation y aceptan `Invoke`, de modo que se pueden enumerar y
        activar sin tocar el raton.
        """
        rect = self.ctrl.BoundingRectangle
        edit = self.ctrl.EditControl(searchDepth=14)
        top = (edit.BoundingRectangle.bottom + 2 if edit.Exists(0, 0)
               else rect.top + 110)
        store = self.ctrl.ButtonControl(searchDepth=14, Name="Store")
        bottom = (store.BoundingRectangle.top - 2 if store.Exists(0, 0)
                  else rect.top + 210)
        table = self.table()
        # El limite derecho descarta la barra lateral de filtros de audio, que
        # tiene botones a la misma altura (teclas del piano, Major/Minor).
        right = (table.BoundingRectangle.right if table is not None
                 else rect.left + int((rect.right - rect.left) * 0.75))

        chips = []
        for node in _walk(self.ctrl, max_depth=8):
            try:
                if node.ControlTypeName != "ButtonControl":
                    continue
                r = node.BoundingRectangle
                if (r.top >= top and r.bottom <= bottom
                        and 0 < r.bottom - r.top < 30 and r.right <= right):
                    chips.append((r.top, r.left, node))
            except Exception:
                continue
        chips.sort(key=lambda item: (item[0], item[1]))
        return [node for _, _, node in chips]

    def chip_label(self, chip, img, origin) -> str:
        rect = chip.BoundingRectangle
        crop = self.crop(img, origin, rect)
        text = _fix(_drop_icon_letters(read(crop))) if crop is not None else ""
        if text:
            return text
        # Los chips estrechos sin texto son el boton "..." que despliega el
        # resto de filtros de esa fila.
        if rect.right - rect.left <= 30:
            return "mas filtros"
        return "sin etiqueta"

    @staticmethod
    def invoke(control) -> bool:
        """Activa un control. Solo se llama cuando la persona lo pide."""
        try:
            control.GetInvokePattern().Invoke()
            return True
        except Exception:
            return False

    # -------------------------------------------------------------- el foco
    def _enclosing_chip(self, target, max_width=400):
        """Rectangulo del chip que envuelve a un control.

        No sirve `GetParentControl`: en este arbol devuelve la barra de busqueda
        entera. Se localiza por geometria el contenedor mas pequeño que rodea al
        boton, que es justamente el chip del filtro.

        El recorrido se poda: solo se desciende por ramas que contienen al boton.
        Ademas de ser mucho mas rapido, evita tocar miles de elementos que pueden
        quedar obsoletos a mitad de recorrido y lanzar errores COM.
        """
        try:
            t = target.BoundingRectangle
        except Exception:
            return None
        best = [None, None]      # [rect, area]

        def contains(r):
            return (r.left <= t.left and r.top <= t.top
                    and r.right >= t.right and r.bottom >= t.bottom)

        def visit(node, depth):
            if depth > 9:
                return
            try:
                children = node.GetChildren()
            except Exception:
                return
            for child in children:
                try:
                    r = child.BoundingRectangle
                    if not contains(r):
                        continue          # esta rama no puede llevar al chip
                    if child.ControlTypeName == "CustomControl":
                        width = r.right - r.left
                        if t.right - t.left < width <= max_width:
                            area = width * (r.bottom - r.top)
                            if best[1] is None or area < best[1]:
                                best[0], best[1] = r, area
                    visit(child, depth + 1)
                except Exception:
                    continue
        visit(self.ctrl, 0)
        return best[0]

    def _tag_chip_label(self, focused, img, origin) -> str:
        """Texto del filtro al que pertenece un boton de cierre.

        El boton solo se llama "TagCloseButton"; el nombre del filtro se dibuja
        en el chip que lo contiene ("Intro Packs x").
        """
        if img is None:
            return ""
        chip = self._enclosing_chip(focused)
        if chip is None:
            return ""
        # Se deja fuera el aspa de cerrar: confunde al OCR en chips cortos.
        try:
            button = focused.BoundingRectangle
            right = button.left if button.left > chip.left else chip.right
        except Exception:
            right = chip.right

        # Primero se lee la franja completa de etiquetas y se reparten las
        # palabras por posicion. Es imprescindible para las de un solo caracter,
        # como la tonalidad "B": aislada no se reconoce, en contexto si.
        strip = self._tag_strip_rect(chip)
        if strip is not None:
            crop = self.crop(img, origin, strip)
            if crop is not None:
                picked = []
                for text, x0, x1 in read_words(crop):
                    centre = strip.left + (x0 + x1) / 2
                    if chip.left <= centre < right:
                        picked.append(text)
                label = _clean_tag(" ".join(picked))
                if label:
                    return label

        # Respaldo: leer el chip por separado. El margen interior evita las
        # esquinas redondeadas del chip, que el umbral confunde con tinta.
        inset = 3
        rect = auto.Rect(chip.left + inset, chip.top + inset, right, chip.bottom - inset)
        crop = self.crop(img, origin, rect)
        if crop is None:
            return ""
        label = _clean_tag(read(crop))
        if label:
            return label
        # Ultimo recurso para etiquetas de uno o dos caracteres, como la
        # tonalidad "B", que el motor descarta por ser glifos aislados.
        return _clean_tag(read_tiled(crop))

    def _tag_strip_rect(self, chip):
        """Franja horizontal que contiene todas las etiquetas activas.

        Va del boton de menu de busqueda hasta donde empieza el cuadro de texto,
        a la altura del chip.
        """
        rect = self.ctrl.BoundingRectangle
        left = rect.left + 12
        menu = self.ctrl.ButtonControl(searchDepth=14, Name="Menu Search")
        if menu.Exists(0, 0):
            left = menu.BoundingRectangle.right + 2
        edit = self.ctrl.EditControl(searchDepth=14)
        right = (edit.BoundingRectangle.left - 2 if edit.Exists(0, 0)
                 else chip.right + 4)
        if right <= left:
            return None
        return auto.Rect(left, chip.top, right, chip.bottom)

    def focus_description(self, img=None, origin=None) -> str:
        """Describe el control con el foco. Es lo que se anuncia al tabular."""
        try:
            focused = auto.GetFocusedControl()
        except Exception:
            return ""
        if focused is None or focused.ProcessId != self.pid:
            return ""
        raw_name = (focused.Name or "").strip()
        try:
            help_text = (focused.GetPropertyValue(30013) or "").strip()  # HelpText
        except Exception:
            help_text = ""

        if raw_name == "TagCloseButton":
            tag = self._tag_chip_label(focused, img, origin)
            return f"quitar filtro {tag}. boton" if tag else "quitar filtro. boton"

        label = FRIENDLY_NAMES.get(raw_name, raw_name)
        if raw_name == "AuditionMasterBuyButton" and img is not None:
            crop = self.crop(img, origin, focused.BoundingRectangle)
            detail = _drop_icon_letters(read(crop)) if crop is not None else ""
            detail = re.sub(r"^BUY\s*", "", detail, flags=re.IGNORECASE).strip()
            if detail:
                label = f"comprar {detail}"
        if not label and img is not None:
            crop = self.crop(img, origin, focused.BoundingRectangle)
            if crop is not None:
                label = read(crop)

        cost = _COST_RE.search(help_text)
        if cost:
            help_text = f"cuesta {_plural_credits(cost.group(1))}"

        role = {
            "ButtonControl": "boton",
            "EditControl": "campo de edicion",
            "ListItemControl": "elemento",
            "TabItemControl": "pestana",
            "SliderControl": "deslizador",
        }.get(focused.ControlTypeName, "")
        return ". ".join(p for p in (label, role, help_text) if p)


def _clean_tag(text: str) -> str:
    """Deja el nombre de un filtro listo para anunciar."""
    # El aspa de cerrar se cuela como una "x" suelta al final.
    text = re.sub(r"[\sx×]+$", "", text or "", flags=re.IGNORECASE).strip()
    return _fix(text)


def _drop_icon_letters(text: str) -> str:
    """Quita las letras sueltas con que el OCR traduce los iconos (lupa -> 'Q')."""
    words = [w for w in text.split() if len(w.strip(".,-_")) > 1]
    return " ".join(words).strip(" .-,")


def _tidy_transport(text: str) -> str:
    """Ordena la barra de transporte: primero el nombre, luego tempo y aviso.

    El OCR devuelve los rotulos de la barra mezclados con el nombre del archivo
    ("a 130 Pitch LOCK o ... BUY ZMR Closed Hat"); aqui se separan.
    """
    if not text:
        return ""
    preview = "vista previa de baja calidad" if "LOW QUALITY" in text.upper() else ""
    # El numero debe estar aislado: en "1-30" (ruido del dibujo de onda) no
    # queremos quedarnos con el "30".
    bpm = re.search(r"(?<![\d\-.])(\d{2,3})(?![\d\-.])", text)
    # Los rotulos se toleran mal leidos ("Pitch" -> "Pitca", "Bpm" -> "8pm").
    cleaned = re.sub(
        r"(LOW QUALITY PREVIEW|BUY|LOCK|Pitc\w?|[8B]pm|[x×÷]\s*2)",
        " ", text, flags=re.IGNORECASE)
    # Se descartan las cifras sueltas del principio (tempo y pitch de los
    # controles) pero se conservan las del nombre, que suelen ser el bpm real.
    tokens = _drop_icon_letters(cleaned).split()
    while tokens and not any(c.isalpha() for c in tokens[0]):
        tokens.pop(0)
    name = " ".join(tokens).strip(" .-,")
    parts = [p for p in (name, f"{bpm.group(1)} pulsos" if bpm else "", preview) if p]
    return ". ".join(parts)


def _walk(control, max_depth=6, _depth=0):
    """Recorre el arbol tolerando elementos que desaparecen a mitad de camino.

    Loopcloud reconstruye partes de su interfaz continuamente; sin esta
    proteccion, un elemento que se invalida durante el recorrido aborta la
    lectura entera con un error COM.
    """
    if _depth > max_depth:
        return
    try:
        children = control.GetChildren()
    except Exception:
        return
    for child in children:
        yield child
        yield from _walk(child, max_depth, _depth + 1)


def _process_name(pid: int) -> str:
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = ctypes.windll.kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if ctypes.windll.kernel32.QueryFullProcessImageNameW(
                handle, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1]
        return ""
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)
