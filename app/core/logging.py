import logging


def configure_logging(level: str = "INFO") -> None:
    """Configura o logging da aplicação.

    O httpx registra a URL completa de cada requisição em nível INFO — e a URL da NASA
    carrega a `api_key` na query string. Por isso os loggers do httpx/httpcore ficam
    em WARNING: a chave nunca deve aparecer em logs.
    """
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
