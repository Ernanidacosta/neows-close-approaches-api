from datetime import date

from fastapi import FastAPI

from app.api.deps import get_today
from app.api.openapi import install_dynamic_openapi
from app.api.routes import router
from app.core.config import get_settings
from app.core.logging import configure_logging

DESCRIPTION = """
Consulta de aproximações de asteroides à Terra coletadas da
[NASA NeoWs](https://api.nasa.gov/) (Near Earth Object Web Service).

Fluxo: `POST /collect` (ou o CLI) busca um período de até 7 dias na NASA e grava no
PostgreSQL; os demais endpoints consultam apenas o banco local.

Sem datas, coleta e consultas usam a janela padrão **hoje .. hoje+6 (UTC)**. Para consultar
dados fora dessa janela, informe `start_date`/`end_date` (formato `YYYY-MM-DD`).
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

    def today() -> date:
        # Mesma fonte de "hoje" dos endpoints, respeitando overrides de dependência (testes).
        return app.dependency_overrides.get(get_today, get_today)()

    install_dynamic_openapi(app, today)
    return app


app = create_app()
