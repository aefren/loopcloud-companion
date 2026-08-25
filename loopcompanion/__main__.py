"""Punto de entrada: `python -m loopcompanion` arranca la compañera."""
from __future__ import annotations

import argparse
import sys

from .companion import Companion, Options
from .model import LoopcloudWindow


def diagnose() -> int:
    """Vuelca por consola lo que la compañera es capaz de leer, sin hablar.

    Sirve para comprobar la calidad del OCR sin tener que escuchar nada.
    """
    window = LoopcloudWindow.find()
    if window is None:
        print("Loopcloud no esta abierto.")
        return 1
    rect = window.ctrl.BoundingRectangle
    print(f"Ventana : {window.ctrl.Name}  pid={window.pid}  hwnd={window.hwnd}")
    print(f"Geometria: {rect.left},{rect.top} {rect.width()}x{rect.height()}")
    print(f"Primer plano: {window.is_foreground()}")

    img, origin = window.capture()
    print(f"\nNavegacion : {window.nav_text(img, origin)!r}")
    print(f"Reproduccion: {window.transport_text(img, origin)!r}")
    print(f"Estado      : {window.status_text(img, origin)!r}")
    print(f"Foco        : {window.focus_description(img, origin)!r}")

    chips = window.filter_chips()
    print(f"\n{len(chips)} filtros fuera del orden de tabulacion:")
    print("  " + " | ".join(window.chip_label(c, img, origin) for c in chips))

    table = window.table()
    if table is None:
        print("\nNo hay lista de sonidos visible.")
        return 0
    columns = window.columns(table)
    print(f"\nColumnas: {[c[0] for c in columns]}")
    rows = window.visible_rows(table)
    selected = window.selected_row(table)
    selected_id = selected.Name if selected is not None else None
    print(f"{len(rows)} filas visibles:\n")
    for row in rows:
        info = window.read_row(row, img, origin, columns)
        mark = " <<< SELECCIONADA" if row.Name == selected_id else ""
        print(f"  {info.name!r}")
        print(f"     etiquetas: {info.tags}")
        print(f"     bpm={info.bpm!r} tono={info.key!r} tipo={info.kind!r} "
              f"precio={info.cost or '-'} creditos{mark}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="loopcompanion",
        description="Compañera de accesibilidad para Loopcloud (solo lectura).",
    )
    parser.add_argument("--diagnose", action="store_true",
                        help="imprime lo que se puede leer y termina")
    parser.add_argument("--verbose", action="store_true",
                        help="muestra por consola todo lo que se anuncia")
    parser.add_argument("--no-focus", action="store_true",
                        help="no anunciar el elemento enfocado al tabular")
    parser.add_argument("--poll", type=float, default=0.15,
                        help="intervalo de vigilancia en segundos (por defecto 0.15)")
    args = parser.parse_args(argv)

    if args.diagnose:
        return diagnose()

    options = Options(poll=args.poll,
                      announce_focus=not args.no_focus,
                      verbose=args.verbose)
    try:
        Companion(options).run()
    except KeyboardInterrupt:
        print("\nCompañera detenida.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
