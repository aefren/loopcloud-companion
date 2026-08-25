"""Salida de voz, en orden de preferencia: Tolk, NVDA y SAPI5 como respaldo.

Hablar por el lector de pantalla es preferible a sintetizar por nuestra cuenta,
porque respeta la voz, la velocidad y el silenciado que ya usa la persona.

  * `Tolk.dll` es una capa universal: detecta sola el lector activo (NVDA, JAWS,
    SuperNova, System Access, ZoomText) y habla por el.
  * `nvdaControllerClient64.dll` habla directamente con NVDA.
  * SAPI5 siempre esta en Windows y cubre el caso en que no haya ninguna DLL.

Basta con dejar las DLL junto a `run.bat`; la deteccion es automatica.
"""
from __future__ import annotations

import ctypes
import os
import queue
import threading

_HERE = os.path.dirname(os.path.abspath(__file__))
_SEARCH_DIRS = [
    _HERE,
    os.path.dirname(_HERE),
    os.getcwd(),
    os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)") + r"\NVDA",
    os.environ.get("PROGRAMFILES", r"C:\Program Files") + r"\NVDA",
]


def _locate(dll_name: str):
    for directory in _SEARCH_DIRS:
        candidate = os.path.join(directory, dll_name)
        if os.path.isfile(candidate):
            return candidate
    return None


class TolkBackend:
    """Capa universal de lectores de pantalla."""

    def __init__(self):
        path = _locate("Tolk.dll")
        if path is None:
            raise FileNotFoundError("Tolk.dll")
        # Tolk carga a su vez el cliente del lector desde su misma carpeta.
        os.add_dll_directory(os.path.dirname(path))
        self._dll = ctypes.windll.LoadLibrary(path)
        self._dll.Tolk_Load()
        self._dll.Tolk_DetectScreenReader.restype = ctypes.c_wchar_p
        self._dll.Tolk_Output.argtypes = [ctypes.c_wchar_p, ctypes.c_bool]
        self._dll.Tolk_Output.restype = ctypes.c_bool
        reader = self._dll.Tolk_DetectScreenReader()
        if not self._dll.Tolk_HasSpeech():
            self._dll.Tolk_Unload()
            raise RuntimeError("Tolk no encontro ningun lector con voz")
        self.name = f"Tolk ({reader})" if reader else "Tolk"

    def speak(self, text: str, interrupt: bool = True):
        self._dll.Tolk_Output(text, interrupt)

    def silence(self):
        self._dll.Tolk_Silence()


class NvdaBackend:
    name = "NVDA"

    def __init__(self):
        path = _locate("nvdaControllerClient64.dll")
        if path is None:
            raise FileNotFoundError("nvdaControllerClient64.dll")
        self._dll = ctypes.windll.LoadLibrary(path)
        if self._dll.nvdaController_testIfRunning() != 0:
            raise RuntimeError("NVDA no esta en ejecucion")

    def speak(self, text: str, interrupt: bool = True):
        if interrupt:
            self._dll.nvdaController_cancelSpeech()
        self._dll.nvdaController_speakText(ctypes.c_wchar_p(text))

    def silence(self):
        self._dll.nvdaController_cancelSpeech()


class SapiBackend:
    name = "SAPI5"
    _PURGE_ASYNC = 1 | 2   # SVSFlagsAsync | SVSFPurgeBeforeSpeak

    def __init__(self, prefer_language: str = "spanish"):
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        self._voice = win32com.client.Dispatch("SAPI.SpVoice")
        for candidate in self._voice.GetVoices():
            if prefer_language.lower() in candidate.GetDescription().lower():
                self._voice.Voice = candidate
                break

    def speak(self, text: str, interrupt: bool = True):
        self._voice.Speak(text, self._PURGE_ASYNC if interrupt else 1)

    def silence(self):
        self._voice.Speak("", self._PURGE_ASYNC)


class Speaker:
    """Cola de voz en su propio hilo, para no bloquear la lectura de la ventana."""

    def __init__(self):
        self._queue: "queue.Queue" = queue.Queue()
        self.backend_name = "?"
        self.last_text = ""
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="voz")
        self._thread.start()
        self._ready.wait(timeout=10)

    def _make_backend(self):
        for factory in (TolkBackend, NvdaBackend):
            try:
                return factory()
            except Exception:
                continue
        return SapiBackend()

    def _run(self):
        backend = self._make_backend()
        self.backend_name = backend.name
        self._ready.set()
        while True:
            text, interrupt = self._queue.get()
            if text is None:
                backend.silence()
                continue
            try:
                backend.speak(text, interrupt)
            except Exception as exc:      # una voz caida no debe tumbar la app
                print(f"[voz] error: {exc}")

    def say(self, text: str, interrupt: bool = True):
        text = (text or "").strip()
        if not text:
            return
        self.last_text = text
        self._queue.put((text, interrupt))

    def repeat(self):
        if self.last_text:
            self._queue.put((self.last_text, True))

    def silence(self):
        with self._queue.mutex:
            self._queue.queue.clear()
        self._queue.put((None, True))
