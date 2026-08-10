"""Arranque de la aplicación."""

from __future__ import annotations

import argparse
import os
import sys

from zyra import APP_NAME, APP_VERSION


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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    # Antes de cualquier import que resuelva rutas.
    if args.data_dir:
        from zyra.config.paths import ENV_DATA_DIR

        os.environ[ENV_DATA_DIR] = args.data_dir

    level = "DEBUG" if args.debug else args.log_level

    from loguru import logger

    from zyra.core.logging import log_environment, setup_logging

    setup_logging(level=level)
    log_environment()

    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication, QDialog

    from zyra.config.paths import resource_path
    from zyra.config.settings import get_settings
    from zyra.config.theme import FONT_FAMILY
    from zyra.core.logging import install_qt_message_handler
    from zyra.data.database import get_db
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

    # El ícono es opcional: si no está, la ventana usa el de Qt.
    icon_path = resource_path("icon.png")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    else:
        logger.debug(f"Sin ícono de ventana ({icon_path} no existe)")

    get_db(echo=args.log_sql)  # crea el esquema antes de que las vistas consulten

    if args.demo or get_settings().seed_demo_data:
        from zyra.data.seed import seed_demo_data

        seed_demo_data()

    from zyra.services import auth_service
    from zyra.ui.dialogs import LoginDialog

    auth_service.ensure_default_admin()

    # Bucle: al cerrar sesión se vuelve al login sin matar el proceso, que es
    # lo que pasa en un cambio de turno.
    while True:
        login = LoginDialog()
        # `QDialog.DialogCode.Accepted`, no `login.Accepted`: en PySide6 el
        # valor vive en el enum de la clase. Por la instancia funciona en
        # runtime, pero el analizador estático no puede verlo.
        if login.exec() != QDialog.DialogCode.Accepted or login.session is None:
            logger.info("Acceso cancelado. Saliendo.")
            return 0

        window = MainWindow()
        window.showMaximized()
        logger.info(f"Ventana principal lista para {login.session.name}.")
        app.exec()

        closing = auth_service.current() is not None
        if closing:
            # La ventana se cerró sin pasar por "cerrar sesión": salir.
            _shutdown()
            return 0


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
