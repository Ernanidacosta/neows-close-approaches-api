from fastapi import FastAPI

from app.api.routes import router
from app.core.config import get_settings
from app.core.logging import configure_logging

DESCRIPTION = """
Consulta de aproximações de asteroides à Terra coletadas da
[NASA NeoWs](https://api.nasa.gov/) (Near Earth Object Web Service).

Fluxo: `POST /collect` (ou o CLI) busca um período de até 7 dias na NASA e grava no
PostgreSQL; os demais endpoints consultam apenas o banco local.
"""

TAGS = [
    {"name": "approaches", "description": "Aproximações de asteroides (consulta ao banco)."},
    {"name": "asteroids", "description": "Asteroides catalogados."},
    {"name": "collect", "description": "Coleta sob demanda na NASA NeoWs."},
    {"name": "health", "description": "Verificação de saúde."},
]


def create_app() -> FastAPI:
    configure_logging(get_settings().log_level)
    app = FastAPI(
        title="NeoWs Close Approaches API",
        version="0.1.0",
        description=DESCRIPTION,
        openapi_tags=TAGS,
    )
    app.include_router(router)
    return app


app = create_app()
