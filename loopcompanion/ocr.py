"""Captura de ventana y OCR afinado para la interfaz oscura de Loopcloud.

Loopcloud esta hecho con JUCE 7.0.9 y dibuja casi todos sus textos a mano, asi
que no llegan a la capa de accesibilidad. Este modulo recupera ese texto:

  * `capture_window` usa PrintWindow(PW_RENDERFULLCONTENT), que copia la ventana
    aunque este tapada por otra o no tenga el foco. Nunca robamos el foco.
  * `read` binariza el recorte con Otsu, detecta sola la polaridad (sirve tanto
    para texto claro sobre fondo oscuro como para los chips de color de las
    etiquetas) y lo amplia antes de pasarlo al OCR de Windows.
"""
from __future__ import annotations

import asyncio
import numpy as np
from PIL import Image
import win32gui
import win32ui
from ctypes import windll

from winsdk.windows.media.ocr import OcrEngine
from winsdk.windows.graphics.imaging import (
    SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode,
)
from winsdk.windows.security.cryptography import CryptographicBuffer

PW_RENDERFULLCONTENT = 2

_ENGINE = OcrEngine.try_create_from_user_profile_languages()
if _ENGINE is None:  # pragma: no cover
    raise RuntimeError(
        "Windows no tiene ningun idioma de OCR instalado. "
        "Anade uno en Configuracion > Hora e idioma > Idioma > Opciones > OCR."
    )


async def _recognize_async(img: Image.Image) -> str:
    img = img.convert("RGBA")
    rgba = img.tobytes()
    bgra = bytearray(len(rgba))
    bgra[0::4] = rgba[2::4]
    bgra[1::4] = rgba[1::4]
    bgra[2::4] = rgba[0::4]
    bgra[3::4] = rgba[3::4]
    buf = CryptographicBuffer.create_from_byte_array(bytes(bgra))
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        buf, BitmapPixelFormat.BGRA8, img.width, img.height,
        BitmapAlphaMode.PREMULTIPLIED,
    )
    result = await _ENGINE.recognize_async(bitmap)
    return " ".join(line.text for line in result.lines).strip()


def recognize(img: Image.Image) -> str:
    return asyncio.run(_recognize_async(img))


async def _recognize_words_async(img: Image.Image):
    img = img.convert("RGBA")
    rgba = img.tobytes()
    bgra = bytearray(len(rgba))
    bgra[0::4] = rgba[2::4]
    bgra[1::4] = rgba[1::4]
    bgra[2::4] = rgba[0::4]
    bgra[3::4] = rgba[3::4]
    buf = CryptographicBuffer.create_from_byte_array(bytes(bgra))
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        buf, BitmapPixelFormat.BGRA8, img.width, img.height,
        BitmapAlphaMode.PREMULTIPLIED,
    )
    result = await _ENGINE.recognize_async(bitmap)
    words = []
    for line in result.lines:
        for word in line.words:
            rect = word.bounding_rect
            words.append((word.text, rect.x, rect.width))
    return words


def read_words(crop: Image.Image, scale: int = 4, margin: int = 12):
    """Reconoce un recorte devolviendo cada palabra con su posicion horizontal.

    Sirve para leer una fila entera de una vez y luego repartir las palabras
    entre los controles que la componen. Es la unica forma de leer etiquetas de
    un solo caracter (la tonalidad "B", por ejemplo): aisladas el motor no las
    reconoce, pero dentro de una linea con contexto si.

    Las posiciones se devuelven en coordenadas del recorte original.
    """
    gray = np.array(crop.convert("L"))
    if gray.size == 0:
        return []
    bw = gray > _otsu(gray)
    if bw.mean() > 0.5:
        bw = ~bw
    ink = bw.mean()
    if ink < 0.002 or ink > 0.45:
        return []
    # No se recorta al contenido: hay que conservar el sistema de coordenadas.
    img = Image.fromarray(((~bw) * 255).astype("uint8"))
    padded = Image.new("L", (img.width + margin * 2, img.height + margin * 2), 255)
    padded.paste(img, (margin, margin))
    big = padded.resize((padded.width * scale, padded.height * scale), Image.LANCZOS)
    words = asyncio.run(_recognize_words_async(big.convert("RGB")))
    return [(text, x / scale - margin, (x + width) / scale - margin)
            for text, x, width in words]


def capture_window(hwnd: int):
    """Devuelve (imagen, (left, top)) de la ventana completa, este tapada o no."""
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    width, height = right - left, bottom - top
    hdc = win32gui.GetWindowDC(hwnd)
    src = win32ui.CreateDCFromHandle(hdc)
    mem = src.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src, width, height)
    mem.SelectObject(bmp)
    try:
        windll.user32.PrintWindow(hwnd, mem.GetSafeHdc(), PW_RENDERFULLCONTENT)
        info = bmp.GetInfo()
        bits = bmp.GetBitmapBits(True)
        img = Image.frombuffer(
            "RGB", (info["bmWidth"], info["bmHeight"]), bits, "raw", "BGRX", 0, 1,
        )
    finally:
        win32gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        src.DeleteDC()
        win32gui.ReleaseDC(hwnd, hdc)
    return img, (left, top)


def _otsu(gray: np.ndarray) -> int:
    hist = np.bincount(gray.ravel(), minlength=256).astype(float)
    total = gray.size
    sum_total = float(np.dot(np.arange(256), hist))
    sum_b = 0.0
    weight_b = 0.0
    best_var = 0.0
    threshold = 128
    for i in range(256):
        weight_b += hist[i]
        if weight_b == 0:
            continue
        weight_f = total - weight_b
        if weight_f == 0:
            break
        sum_b += i * hist[i]
        mean_b = sum_b / weight_b
        mean_f = (sum_total - sum_b) / weight_f
        var = weight_b * weight_f * (mean_b - mean_f) ** 2
        if var > best_var:
            best_var = var
            threshold = i
    return threshold


def _drop_underscores(bw: np.ndarray, min_run: int = 5) -> np.ndarray:
    """Borra los guiones bajos de los nombres de archivo.

    El motor de Windows trata `HMTR_126_Hat_Loop` como una sola palabra y falla.
    Los guiones viven en una banda por debajo de la linea base, separada del
    cuerpo de las letras por una fila casi vacia; ahi eliminamos solo los trazos
    horizontales largos, de modo que los descendentes de p/g/y (trazos cortos)
    sobreviven y `Loop` no se convierte en `LOOD`.
    """
    height, width = bw.shape
    if height < 6:
        return bw
    profile = bw.sum(axis=1)
    peak = profile.max()
    gap = None
    for y in range(int(height * 0.5), height):
        if profile[y] < 0.15 * peak:
            gap = y
            break
    if gap is None:
        return bw
    out = bw.copy()
    for y in range(gap, height):
        x = 0
        while x < width:
            if out[y, x]:
                start = x
                while x < width and out[y, x]:
                    x += 1
                if x - start >= min_run:
                    out[y, start:x] = False
            else:
                x += 1
    return out


def prep(crop: Image.Image, scale: int = 4, drop_underscores: bool = False):
    """Binariza, recorta al contenido y amplia. Devuelve None si no hay texto."""
    gray = np.array(crop.convert("L"))
    if gray.size == 0:
        return None
    bw = gray > _otsu(gray)
    if bw.mean() > 0.5:          # el texto siempre es la clase minoritaria
        bw = ~bw
    ink = bw.mean()
    if ink < 0.004 or ink > 0.45:   # celda vacia o recorte sin texto legible
        return None
    ys, xs = np.where(bw)
    if len(xs) == 0:
        return None
    bw = bw[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    if drop_underscores:
        bw = _drop_underscores(bw)
    img = Image.fromarray(((~bw) * 255).astype("uint8"))
    # El margen es necesario, no decorativo: con solo 5 px el motor de Windows
    # se niega a leer recortes muy pequenos (el chip "MIDI" salia vacio).
    margin = 12
    padded = Image.new("L", (img.width + margin * 2, img.height + margin * 2), 255)
    padded.paste(img, (margin, margin))
    big = padded.resize((padded.width * scale, padded.height * scale), Image.LANCZOS)
    return big.convert("RGB")


def read(crop: Image.Image, drop_underscores: bool = False) -> str:
    prepared = prep(crop, drop_underscores=drop_underscores)
    return recognize(prepared) if prepared is not None else ""


def read_tiled(crop: Image.Image, copies: int = 3, gap: int = 6,
               scale: int = 6, margin: int = 20) -> str:
    """Lee un texto de uno o dos caracteres repitiendolo varias veces.

    El motor de Windows descarta los glifos aislados muy estrechos: la etiqueta
    de tonalidad "B" no se reconoce ni ampliada ni con margen. Repetida tres
    veces si la lee ("BBB"), porque deja de parecer ruido y pasa a parecer una
    palabra. Se devuelve la unidad que se repite, o cadena vacia si el resultado
    no es una repeticion limpia.
    """
    gray = np.array(crop.convert("L"))
    if gray.size == 0:
        return ""
    bw = gray > _otsu(gray)
    if bw.mean() > 0.5:
        bw = ~bw
    ys, xs = np.where(bw)
    if len(xs) == 0:
        return ""
    glyph = bw[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    unit_img = Image.fromarray(((~glyph) * 255).astype("uint8"))

    width = unit_img.width * copies + gap * (copies - 1)
    strip = Image.new("L", (width, unit_img.height), 255)
    for index in range(copies):
        strip.paste(unit_img, (index * (unit_img.width + gap), 0))
    padded = Image.new("L", (strip.width + margin * 2, strip.height + margin * 2), 255)
    padded.paste(strip, (margin, margin))
    big = padded.resize((padded.width * scale, padded.height * scale), Image.LANCZOS)

    compact = recognize(big.convert("RGB")).replace(" ", "")
    if not compact:
        return ""
    if len(compact) % copies == 0:
        size = len(compact) // copies
        first = compact[:size]
        if all(compact[k * size:(k + 1) * size] == first for k in range(copies)):
            return first
    if len(set(compact)) == 1:      # "BBBB": se leyo una copia de mas
        return compact[0]
    return ""
