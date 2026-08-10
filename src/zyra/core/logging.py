"""Configuración de loguru.

Pensado para que, corriendo desde VSCode en la Mac, se vea exactamente qué está
pasando: consola con colores, ruta y línea de cada mensaje, y captura de errores
que de otro modo Qt se tragaría en silencio.

El monolito llamaba `logger.add(...)` al importarse, así que cualquier import
creaba `santos_pos.log` en el directorio actual. Aquí es explícito.
"""

from __future__ import annotations

import os
import sys
import traceback
from types import TracebackType

from loguru import logger

from zyra.config.paths import log_dir

_configured = False

#: Formato de consola: hora corta, nivel con color, origen y mensaje.
CONSOLE_FORMAT = (
    "<green>{time:HH:mm:ss.SSS}</green> "
    "<level>{level: <8}</level> "
    "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> "
    "<level>{message}</level>"
)

FILE_FORMAT = (
    "{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | "
    "{name}:{function}:{line} | {message}"
)


def setup_logging(
    level: str = "INFO",
    to_console: bool = True,
    capture_exceptions: bool = True,
) -> None:
    """Idempotente: llamarla dos veces no duplica sinks.

    `ZYRA_LOG_LEVEL` en el entorno gana sobre el argumento, para subir a DEBUG
    sin tocar código ni argumentos.
    """
    global _configured
    if _configured:
        return

    level = os.environ.get("ZYRA_LOG_LEVEL", level).upper()

    logger.remove()

    if to_console and sys.stderr is not None:
        logger.add(
            sys.stderr,
            level=level,
            format=CONSOLE_FORMAT,
            colorize=True,
            backtrace=True,
            # diagnose=True imprime los valores de las variables locales en el
            # traceback. Muy útil desarrollando, pero filtraría datos del
            # negocio en el log de un cliente: sólo en DEBUG.
            diagnose=(level == "DEBUG"),
        )

    logger.add(
        log_dir() / "zyra.log",
        level=level,
        format=FILE_FORMAT,
        rotation="10 MB",
        retention="60 days",
        encoding="utf-8",
        enqueue=True,
        backtrace=True,
        diagnose=False,
    )

    # Un archivo aparte sólo con errores. Cuando un cliente reporta un
    # problema, esto es lo que hay que pedirle: son unas pocas líneas en vez
    # de 10 MB.
    logger.add(
        log_dir() / "errores.log",
        level="ERROR",
        format=FILE_FORMAT,
        rotation="2 MB",
        retention="180 days",
        encoding="utf-8",
        enqueue=True,
        backtrace=True,
        diagnose=False,
    )

    if capture_exceptions:
        _install_exception_hooks()

    _configured = True
    logger.debug(f"Logging configurado en {level} → {log_dir()}")


def _install_exception_hooks() -> None:
    """Manda al log lo que se perdería en silencio.

    Una excepción dentro de un slot de Qt no propaga al `except` de nadie: Qt
    la imprime en stderr y sigue. Si la app corre sin consola, desaparece.
    """

    def handle_exception(
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_traceback: TracebackType | None,
    ) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        logger.opt(exception=(exc_type, exc_value, exc_traceback)).critical(
            "Excepción no capturada"
        )

    sys.excepthook = handle_exception

    try:
        import threading

        def handle_thread_exception(args) -> None:
            logger.opt(
                exception=(args.exc_type, args.exc_value, args.exc_traceback)
            ).critical(f"Excepción no capturada en el hilo {args.thread.name}")

        threading.excepthook = handle_thread_exception
    except Exception:  # pragma: no cover - depende de la versión de Python
        pass


def install_qt_message_handler() -> None:
    """Redirige los mensajes internos de Qt a loguru.

    Los avisos de Qt ("QLayout: Attempting to add QLayout…", plugins que no
    cargan) van a stderr por su cuenta. Pasarlos por loguru los deja en el
    archivo junto al resto, que es donde se buscan después.

    Se llama desde `app.py` después de crear la QApplication.
    """
    from PySide6.QtCore import QtMsgType, qInstallMessageHandler

    levels = {
        QtMsgType.QtDebugMsg: "DEBUG",
        QtMsgType.QtInfoMsg: "INFO",
        QtMsgType.QtWarningMsg: "WARNING",
        QtMsgType.QtCriticalMsg: "ERROR",
        QtMsgType.QtFatalMsg: "CRITICAL",
    }

    def handler(mode, context, message: str) -> None:
        level = levels.get(mode, "INFO")
        location = ""
        if context.file:
            location = f" ({context.file}:{context.line})"
        logger.bind(qt=True).log(level, f"[Qt] {message}{location}")

    qInstallMessageHandler(handler)


def log_environment() -> None:
    """Vuelca el entorno al arrancar.

    Cuando algo falla sólo en la máquina de un cliente, esto es lo primero que
    se revisa: versión, plataforma, dónde está la base y si corre compilado.
    """
    import platform

    from zyra import APP_NAME, APP_VERSION
    from zyra.config.paths import data_dir, database_url, is_frozen

    logger.info(f"{APP_NAME} v{APP_VERSION}")
    logger.info(f"  Python    {sys.version.split()[0]} ({platform.machine()})")
    logger.info(f"  Sistema   {platform.system()} {platform.release()}")
    logger.info(f"  Compilado {'sí' if is_frozen() else 'no (corriendo desde código)'}")
    logger.info(f"  Datos     {data_dir()}")
    logger.info(f"  Base      {database_url()}")


def log_call(function):
    """Decorador que registra entrada, salida y duración de una función.

    Para colgarlo temporalmente de algo que se sospecha lento o que no se
    entiende. No dejarlo puesto en producción.
    """
    import functools
    import time

    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        started = time.perf_counter()
        logger.debug(f"→ {function.__name__}()")
        try:
            result = function(*args, **kwargs)
        except Exception:
            logger.exception(f"✗ {function.__name__}() falló")
            raise
        elapsed = (time.perf_counter() - started) * 1000
        logger.debug(f"← {function.__name__}() en {elapsed:.1f} ms")
        return result

    return wrapper


def excepthook_traceback() -> str:
    """El traceback actual como texto, para meterlo en un diálogo de error."""
    return "".join(traceback.format_exc())
