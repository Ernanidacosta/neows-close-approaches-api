import logging

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"

_UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


def configure_logging(level: str = "INFO") -> None:
    """Configura o logging da aplicação em texto, num formato único.

    - Os loggers do uvicorn perdem os handlers próprios e propagam para o root, de modo que
      logs da aplicação, de acesso e do servidor saem no mesmo formato. O uvicorn configura
      os loggers dele antes de importar a aplicação, então este ajuste prevalece.
    - O httpx registra a URL completa de cada requisição em nível INFO — e a URL da NASA
      carrega a `api_key` na query string. Por isso os loggers do httpx/httpcore ficam
      em WARNING: a chave nunca deve aparecer em logs.
    """
    logging.basicConfig(level=level.upper(), format=LOG_FORMAT)
    for name in _UVICORN_LOGGERS:
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
