"""Arranque de la aplicación."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from zyra import APP_NAME, APP_VERSION
from zyra.config.paths import is_frozen


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zyra", description=f"{APP_NAME} — Punto de Venta"
    )
    parser.add_argument(
        "--version", action="version", version=f"{APP_NAME} {APP_VERSION}"
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Siembra datos de ejemplo si la base está vacía.",
    )
    parser.add_argument(
        "--demo-anio",
        action="store_true",
        help="Siembra un año de operación inventada (ventas, compras, fiados, devoluciones).",
    )
    parser.add_argument(
        "--dias",
        type=int,
        default=365,
        metavar="N",
        help="Días que genera --demo-anio (365 por defecto).",
    )
    parser.add_argument(
        "--semilla",
        type=int,
        default=2026,
        metavar="N",
        help="Semilla de --demo-anio: la misma semilla da exactamente los mismos datos.",
    )
    parser.add_argument(
        "--autoprueba",
        action="store_true",
        help="Recorre vender, devolver, respaldar, importar y las ventanas en una carpeta temporal y dice si todo funciona.",
    )
    parser.add_argument(
        "--autoprueba-salida",
        metavar="ARCHIVO",
        help="Dónde guardar el reporte de --autoprueba (por omisión, en la carpeta temporal del sistema).",
    )
    parser.add_argument(
        "--autoprueba-aviso",
        action="store_true",
        help="Al terminar --autoprueba, muestra el resultado en una ventana (para el .exe, que no tiene consola).",
    )
    parser.add_argument(
        "--data-dir",
        metavar="RUTA",
        help="Carpeta de datos alternativa (modo portable o pruebas).",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Log en DEBUG, con valores de variables en los tracebacks.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    parser.add_argument(
        "--log-sql",
        action="store_true",
        help="Muestra cada consulta SQL que ejecuta SQLAlchemy.",
    )
    if not is_frozen():
        # Sólo en desarrollo: el binario compilado no trae estas opciones.
        depuracion = parser.add_argument_group("depuración de layout (sólo en desarrollo)")
        depuracion.add_argument(
            "--debug-layout",
            action="store_true",
            help="Arranca con los contornos del modo DEBUG encendidos (Ctrl+Shift+D los alterna).",
        )
        depuracion.add_argument(
            "--debug-layout-dump",
            metavar="CARPETA",
            help="Guarda un PNG con contornos por pantalla, pestaña, ventana y tamaño, más un reporte. "
            "Requiere --demo-anio.",
        )
    return parser


def configure_runtime(args: argparse.Namespace) -> None:
    """Selecciona datos antes de importar servicios; las demos están aisladas."""
    from zyra.config.paths import ENV_DATA_DIR, _platform_data_dir, project_root

    demo = args.demo or args.demo_anio
    os.environ["ZYRA_DEMO_MODE"] = "year" if args.demo_anio else ("basic" if demo else "")
    if demo:
        default = (_platform_data_dir().with_name("Zyra-Demo") if is_frozen()
                   else project_root() / (".zyra-demo-anio" if args.demo_anio else ".zyra-demo"))
        from pathlib import Path

        destination = Path(args.data_dir).expanduser() if args.data_dir else default
        if destination.resolve() == _platform_data_dir().resolve():
            raise ValueError("La demo necesita una carpeta distinta de los datos del negocio.")
        os.environ[ENV_DATA_DIR] = str(destination)
        # Un override de base heredado podría desviar la demo al negocio real.
        os.environ.pop("ZYRA_DATABASE_URL", None)
    elif args.data_dir:
        os.environ[ENV_DATA_DIR] = args.data_dir


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.autoprueba:  # antes de tocar nada: usa su propia carpeta temporal, nunca los datos del negocio
        from zyra.selftest import run as run_selftest

        return run_selftest(args.autoprueba_salida, notify=args.autoprueba_aviso)
    dump_dir = getattr(args, "debug_layout_dump", None)
    if dump_dir and not args.demo_anio:
        build_parser().error("--debug-layout-dump necesita --demo-anio: no toca los datos del negocio.")

    try:
        configure_runtime(args)
    except ValueError as exc:
        build_parser().error(str(exc))

    level = "DEBUG" if args.debug else args.log_level

    from loguru import logger

    from zyra.core.logging import log_environment, setup_logging

    setup_logging(level=level)
    log_environment()

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication, QDialog

    from zyra.config.paths import resource_path
    from zyra.config.theme import FONT_FAMILY
    from zyra.core.logging import install_qt_message_handler
    from zyra.data.database import get_db
    from zyra.ui.debug.layout import install as install_layout_debug
    from zyra.ui.main_window import MainWindow
    from zyra.ui.style import apply_palette

    app = QApplication(sys.argv if argv is None else [sys.argv[0], *argv])
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")

    install_qt_message_handler()
    apply_palette(app)
    app.setFont(QFont(FONT_FAMILY, 10))
    layout_debugger = install_layout_debug(app, start_enabled=getattr(args, "debug_layout", False))

    # El ícono es opcional: si no está, la ventana usa el de Qt.
    icon_path = resource_path("icon.png")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    else:
        logger.debug(f"Sin ícono de ventana ({icon_path} no existe)")

    get_db(echo=args.log_sql)  # crea el esquema antes de que las vistas consulten

    if args.demo_anio:
        from zyra.data.demo_year import seed_year

        seed_year(days=max(1, args.dias), seed=args.semilla)
    elif args.demo:
        from zyra.data.seed import seed_demo_data

        seed_demo_data()

    from zyra.services import auth_service, setup_service
    from zyra.ui.dialogs import LoginDialog, OnboardingDialog

    session = None
    if args.demo_anio or args.demo:
        # Los datos demo traen usuarios de ejemplo con el ADMIN de siempre.
        auth_service.ensure_default_admin()
    elif setup_service.is_first_run():
        # Base vacía: asistente para crear el negocio y al dueño, o traer un
        # respaldo. Ya no se crea un ADMIN con PIN 1234 que nadie cambia.
        wizard = OnboardingDialog()
        if wizard.exec() != QDialog.DialogCode.Accepted:
            logger.info("Asistente de primer arranque cancelado. Saliendo.")
            return 0
        session = wizard.session  # None si se restauró un respaldo

    if dump_dir:
        # El volcado entra como la dueña de la demo: nadie teclea el PIN.
        from zyra.ui.debug.dump import DEMO_LOGIN

        session = auth_service.login(*DEMO_LOGIN)

    # Bucle: al cerrar sesión se vuelve al login sin matar el proceso, que es
    # lo que pasa en un cambio de turno.
    while True:
        if session is None:
            login = LoginDialog()
            # `QDialog.DialogCode.Accepted`, no `login.Accepted`: en PySide6 el
            # valor vive en el enum de la clase. Por la instancia funciona en
            # runtime, pero el analizador estático no puede verlo.
            if login.exec() != QDialog.DialogCode.Accepted or login.session is None:
                logger.info("Acceso cancelado. Saliendo.")
                return 0
            session = login.session

        window = MainWindow()
        # El tamaño lo decide la ventana: recuerda cómo se cerró la última vez.
        window.show()
        if args.demo_anio:
            window.navigate_to("Dashboard")
        if dump_dir:
            QTimer.singleShot(0, lambda w=window: _run_dump(app, w, layout_debugger, Path(dump_dir)))
        logger.info(f"Ventana principal lista para {session.name}.")
        session = None
        app.exec()

        closing = auth_service.current() is not None
        if closing:
            # La ventana se cerró sin pasar por "cerrar sesión": salir.
            _shutdown()
            return 0


def _run_dump(app, window, debugger, folder: Path) -> None:
    """Corre el volcado dentro del bucle de eventos y cierra la app al terminar."""
    from loguru import logger

    from zyra.ui.debug.dump import REPORT_NAME, dump_screens

    try:
        problems = dump_screens(window, folder, app, debugger)
        logger.info(f"Volcado en {folder}: {problems} desbordes. Revisa {REPORT_NAME}.")
    except Exception:
        logger.exception("El volcado de pantallas falló")
    finally:
        app.quit()


def _shutdown() -> None:
    """Tareas de cierre. Ninguna debe impedir que la app cierre."""
    from loguru import logger

    from zyra.config.settings import get_settings

    try:
        if get_settings().auto_backup:
            from zyra.services import backup_service

            path = backup_service.auto_backup(get_settings().auto_backup_keep)
            if path is not None:
                logger.info(f"Respaldo automático: {path.name}")
    except Exception:
        # Un respaldo fallido no puede dejar la app colgada al cerrar.
        logger.exception("El respaldo automático de cierre falló")


if __name__ == "__main__":
    raise SystemExit(main())
