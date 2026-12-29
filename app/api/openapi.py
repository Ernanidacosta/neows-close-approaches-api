"""Schema OpenAPI com as datas padrão do dia.

O FastAPI gera o schema uma vez e o guarda em `app.openapi_schema`. Os defaults de
`start_date`/`end_date` dependem de "hoje", então a cada chamada o schema base (em cache)
é copiado e recebe as datas do dia — assim o Swagger UI já abre com os campos preenchidos.
"""

import copy
from collections.abc import Callable
from datetime import date
from typing import Any

from fastapi import FastAPI

from app.core.dates import resolve_date_range

DATE_PARAMS = ("start_date", "end_date")


def with_date_defaults(schema: dict[str, Any], today: date) -> dict[str, Any]:
    """Devolve uma cópia do schema com default = hoje / hoje+6 nos parâmetros de data."""
    start, end = resolve_date_range(None, None, today)
    defaults = {"start_date": start.isoformat(), "end_date": end.isoformat()}
    result = copy.deepcopy(schema)
    for path_item in result.get("paths", {}).values():
        for operation in path_item.values():
            for param in operation.get("parameters", []):
                if param.get("in") == "query" and param.get("name") in defaults:
                    param["schema"]["default"] = defaults[param["name"]]
    return result


def install_dynamic_openapi(app: FastAPI, today: Callable[[], date]) -> None:
    """Substitui `app.openapi` por uma versão que injeta as datas do dia a cada chamada."""
    build_base_schema = app.openapi  # método padrão do FastAPI (com cache)

    def openapi() -> dict[str, Any]:
        return with_date_defaults(build_base_schema(), today())

    app.openapi = openapi  # type: ignore[method-assign]
