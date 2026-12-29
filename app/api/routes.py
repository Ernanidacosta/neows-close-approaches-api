import logging
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_feed_client, get_today, require_collect_token
from app.api.schemas import (
    AsteroidDetail,
    CloseApproachOut,
    CloseApproachPage,
    CollectOut,
    ErrorOut,
    HealthOut,
)
from app.clients.nasa_neows import NasaApiError
from app.core.dates import InvalidDateRangeError, resolve_date_range
from app.services import queries
from app.services.collector import FeedClient, collect_feed

logger = logging.getLogger(__name__)

router = APIRouter()

DbSession = Annotated[Session, Depends(get_db)]
Today = Annotated[date, Depends(get_today)]

_DATE_FORMAT = "Formato YYYY-MM-DD, dia UTC, inclusivo."
_QUERY_WINDOW_NOTE = (
    "A consulta não tem limite de tamanho: para ver dados fora da janela padrão "
    "(hoje .. hoje+6), informe as datas explicitamente."
)
_COLLECT_WINDOW_NOTE = "A coleta aceita no máximo 7 dias (limite da NASA)."


def _start_date_param(note: str):
    return Query(
        description=(
            f"Data inicial. {_DATE_FORMAT} Padrão: hoje (UTC); se só `end_date` for "
            f"informado, `end_date` - 6 dias. {note}"
        )
    )


def _end_date_param(note: str):
    return Query(
        description=(
            f"Data final. {_DATE_FORMAT} Padrão: hoje + 6 dias (UTC); se só `start_date` for "
            f"informado, `start_date` + 6 dias. {note}"
        )
    )


Hazardous = Annotated[
    bool | None,
    Query(description="Filtra por asteroides potencialmente perigosos (true) ou não (false)."),
]


def _filters(
    today: Today,
    start_date: Annotated[date | None, _start_date_param(_QUERY_WINDOW_NOTE)] = None,
    end_date: Annotated[date | None, _end_date_param(_QUERY_WINDOW_NOTE)] = None,
    hazardous: Hazardous = None,
) -> queries.ApproachFilters:
    try:
        start, end = resolve_date_range(start_date, end_date, today)
    except InvalidDateRangeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return queries.ApproachFilters(start_date=start, end_date=end, hazardous=hazardous)


Filters = Annotated[queries.ApproachFilters, Depends(_filters)]


@router.get(
    "/health",
    response_model=HealthOut,
    tags=["health"],
    summary="Verifica a API e a conexão com o banco",
    responses={503: {"model": ErrorOut, "description": "Banco de dados indisponível."}},
)
def health(db: DbSession) -> HealthOut:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        # Só o tipo da exceção: a mensagem do driver pode conter host/usuário do DSN.
        logger.error("health check failed: database unavailable (%s)", type(exc).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "database unavailable") from exc
    return HealthOut(status="ok", database="ok")


@router.get(
    "/approaches",
    response_model=CloseApproachPage,
    tags=["approaches"],
    summary="Lista aproximações com filtros, ordenação e paginação",
    description="Sem datas, consulta a janela padrão: hoje .. hoje+6 (UTC).",
)
def list_approaches(
    db: DbSession,
    filters: Filters,
    order_by: Annotated[
        queries.ApproachOrder,
        Query(description="Campo de ordenação: data, distância de passagem ou velocidade."),
    ] = queries.ApproachOrder.approach_at,
    direction: Annotated[
        queries.SortDirection, Query(description="Direção da ordenação.")
    ] = queries.SortDirection.asc,
    limit: Annotated[int, Query(ge=1, le=500, description="Itens por página.")] = 50,
    offset: Annotated[int, Query(ge=0, description="Itens a pular.")] = 0,
) -> CloseApproachPage:
    total, items = queries.list_approaches(db, filters, order_by, direction, limit, offset)
    return CloseApproachPage(
        start_date=filters.start_date,
        end_date=filters.end_date,
        total=total,
        limit=limit,
        offset=offset,
        items=[CloseApproachOut.model_validate(item) for item in items],
    )


@router.get(
    "/approaches/closest",
    response_model=CloseApproachOut,
    tags=["approaches"],
    summary="Aproximação de menor distância no período",
    description="Sem datas, considera a janela padrão: hoje .. hoje+6 (UTC).",
    responses={404: {"model": ErrorOut, "description": "Nenhuma aproximação no período."}},
)
def closest_approach(db: DbSession, filters: Filters) -> CloseApproachOut:
    approach = queries.get_closest_approach(db, filters)
    if approach is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"no close approaches found between {filters.start_date} and {filters.end_date}",
        )
    return CloseApproachOut.model_validate(approach)


@router.get(
    "/asteroids/{neo_id}",
    response_model=AsteroidDetail,
    tags=["asteroids"],
    summary="Detalhes de um asteroide e seu histórico de aproximações",
    responses={404: {"model": ErrorOut, "description": "Asteroide não encontrado."}},
)
def get_asteroid(db: DbSession, neo_id: str) -> AsteroidDetail:
    asteroid = queries.get_asteroid(db, neo_id)
    if asteroid is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"asteroid {neo_id} not found")
    return AsteroidDetail.model_validate(asteroid)


@router.post(
    "/collect",
    response_model=CollectOut,
    tags=["collect"],
    summary="Coleta dados da NASA NeoWs para o período (máx. 7 dias)",
    description=(
        "Executa a mesma coleta do CLI. Sem datas, coleta hoje .. hoje+6 (UTC). "
        "Idempotente: repetir a coleta não duplica registros. "
        "Se o servidor define `COLLECT_TOKEN`, exige o header `X-Collect-Token` "
        "(no Swagger, use o botão Authorize)."
    ),
    dependencies=[Depends(require_collect_token)],
    responses={
        401: {"model": ErrorOut, "description": "Token de coleta ausente ou inválido."},
        422: {"description": "Período inválido."},
        502: {"model": ErrorOut, "description": "Falha ao consultar a NASA."},
    },
)
def collect(
    db: DbSession,
    client: Annotated[FeedClient, Depends(get_feed_client)],
    today: Today,
    start_date: Annotated[date | None, _start_date_param(_COLLECT_WINDOW_NOTE)] = None,
    end_date: Annotated[date | None, _end_date_param(_COLLECT_WINDOW_NOTE)] = None,
) -> CollectOut:
    try:
        start, end = resolve_date_range(start_date, end_date, today)
        result = collect_feed(db, client, start, end)
    except InvalidDateRangeError as exc:
        logger.info("collect rejected: %s", exc)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except NasaApiError as exc:
        # A mensagem de NasaApiError já é higienizada (nunca contém a chave).
        logger.warning("collect %s..%s failed: %s", start, end, exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return CollectOut.model_validate(result, from_attributes=True)
