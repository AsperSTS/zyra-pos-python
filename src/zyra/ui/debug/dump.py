"""Volcado de pantallas con contornos, para revisar layout sin adivinar.

Recorre cada sección, cada pestaña y cada ventana emergente (las de
`scenarios.py`) en varios tamaños, y guarda un PNG por captura con los
contornos del modo DEBUG encendidos. `reporte.txt` dice qué encontró el
detector en cada una. Cada tamaño va en su propia carpeta.

Sólo corre con datos de demostración (`--demo-anio`): nunca toca el negocio.
"""

from __future__ import annotations

import re
import time
import unicodedata
from pathlib import Path

from PySide6.QtWidgets import QApplication, QWidget

from zyra.ui.debug.layout import LayoutDebugger
from zyra.ui.debug.overflow import find_overflow

#: Dueña de los datos de `--demo-anio`. No sirve con ningún otro negocio.
DEMO_LOGIN = ("ROSA", "5829")

#: 1093×614 es 1366×768 con Windows al 125 %, que es lo que queda útil de verdad.
#: Los otros dos son escritorios al 100 %.
DUMP_SIZES = ((1093, 614), (1280, 720), (1920, 1080))

REPORT_NAME = "reporte.txt"


def settle(app: QApplication, timeout: float = 15.0) -> None:
    """Deja terminar las consultas en segundo plano de las vistas."""
    from zyra.ui.data_refresh import DataRefreshController

    deadline = time.monotonic() + timeout
    for _ in range(4):
        app.processEvents()
    while any(c.busy for w in app.topLevelWidgets() for c in w.findChildren(DataRefreshController)):
        if time.monotonic() > deadline:
            raise TimeoutError("Una consulta de la pantalla no terminó")
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


def _slug(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-") or "captura"


class _Recorder:
    """Escribe los PNG y las líneas del reporte de un tamaño."""

    def __init__(self, app: QApplication, debugger: LayoutDebugger, folder: Path, report: list[str]):
        self.app = app
        self.debugger = debugger
        self.folder = folder
        self.report = report
        self.shots = 0
        self.problems = 0

    def shot(self, name: str, host: QWidget) -> None:
        self.debugger.refresh_now()
        self.shots += 1
        found = find_overflow(host)
        self.problems += len(found)
        path = self.folder / f"{self.shots:02d}-{_slug(name)}.png"
        if not host.grab().save(str(path)):
            self.report.append(f"  {name}: no se pudo guardar {path.name}")
        estado = "sin desbordes" if not found else f"{len(found)} desbordes"
        self.report.append(f"  {name} · {host.width()}×{host.height()} · {estado}")
        self.report += [f"      - {message}" for message in found]


def _sections(window, recorder: _Recorder) -> None:
    from zyra.ui.sidebar import NAV_ITEMS

    for index, item in enumerate(NAV_ITEMS):
        window.navigate(index)
        settle(recorder.app)
        tabs = getattr(window.views[index], "tabs", None)
        for tab in range(tabs.count() if tabs is not None else 1):
            if tabs is not None:
                tabs.setCurrentIndex(tab)
                settle(recorder.app)
            name = item.label if tabs is None else f"{item.label} / {tabs.tabText(tab)}"
            recorder.shot(name, window)


def _dialogs(recorder: _Recorder) -> None:
    from zyra.ui.debug.scenarios import dialog_scenarios

    for name, dialog, steps in dialog_scenarios():
        dialog.show()
        settle(recorder.app)
        recorder.shot(name, dialog)
        for number, step in enumerate(steps, start=1):
            step()
            settle(recorder.app)
            recorder.shot(f"{name} (paso {number})", dialog)
        tabs = getattr(dialog, "tabs", None)
        if tabs is not None:
            for index in range(tabs.count()):
                tabs.setCurrentIndex(index)
                settle(recorder.app)
                recorder.shot(f"{name} / {tabs.tabText(index)}", dialog)
        dialog.close()


def dump_screens(
    window: QWidget,
    out_dir: Path,
    app: QApplication,
    debugger: LayoutDebugger,
    sizes: tuple[tuple[int, int], ...] = DUMP_SIZES,
    dialogs: bool = True,
) -> int:
    """Guarda los PNG y `reporte.txt` en `out_dir`. Devuelve los desbordes encontrados."""
    out_dir.mkdir(parents=True, exist_ok=True)
    debugger.set_enabled(True)
    report: list[str] = []
    total = 0
    for width, height in sizes:
        folder = out_dir / f"{width}x{height}"
        folder.mkdir(exist_ok=True)
        window.showNormal()
        window.resize(width, height)
        window.show()
        settle(app)
        report.append(f"== {width}×{height} · ventana real {window.width()}×{window.height()}")
        recorder = _Recorder(app, debugger, folder, report)
        _sections(window, recorder)
        if dialogs:
            report.append("  -- ventanas emergentes")
            _dialogs(recorder)
        report.append(f"   subtotal: {recorder.problems} desbordes en {recorder.shots} capturas")
        total += recorder.problems
    report.append(f"TOTAL: {total} desbordes")
    (out_dir / REPORT_NAME).write_text("\n".join(report) + "\n", encoding="utf-8")
    return total
