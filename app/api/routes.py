from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_feed_client
from app.api.schemas import (
    AsteroidDetail,
    CloseApproachOut,
    CloseApproachPage,
    CollectOut,
    ErrorOut,
    HealthOut,
)
from app.clients.nasa_neows import InvalidDateRangeError, NasaApiError, default_date_range
from app.services import queries
from app.services.collector import FeedClient, collect_feed

router = APIRouter()

DbSession = Annotated[Session, Depends(get_db)]
StartDate = Annotated[
    date | None, Query(description="Data inicial (UTC, inclusiva), formato YYYY-MM-DD.")
]
EndDate = Annotated[
    date | None, Query(description="Data final (UTC, inclusiva), formato YYYY-MM-DD.")
]
Hazardous = Annotated[
    bool | None,
    Query(description="Filtra por asteroides potencialmente perigosos (true) ou não (false)."),
]


def _filters(
    start_date: StartDate = None, end_date: EndDate = None, hazardous: Hazardous = None
) -> queries.ApproachFilters:
    if start_date and end_date and end_date < start_date:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "end_date must be on or after start_date"
        )
    return queries.ApproachFilters(start_date=start_date, end_date=end_date, hazardous=hazardous)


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
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "database unavailable") from exc
    return HealthOut(status="ok", database="ok")


@router.get(
    "/approaches",
    response_model=CloseApproachPage,
    tags=["approaches"],
    summary="Lista aproximações com filtros, ordenação e paginação",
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
    responses={404: {"model": ErrorOut, "description": "Nenhuma aproximação no período."}},
)
def closest_approach(db: DbSession, filters: Filters) -> CloseApproachOut:
    approach = queries.get_closest_approach(db, filters)
    if approach is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no close approaches found for the period")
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
        "Executa a mesma coleta do CLI. Sem datas, coleta hoje (UTC) + 6 dias. "
        "Idempotente: repetir a coleta não duplica registros."
    ),
    responses={
        422: {"description": "Período inválido."},
        502: {"model": ErrorOut, "description": "Falha ao consultar a NASA."},
    },
)
def collect(
    db: DbSession,
    client: Annotated[FeedClient, Depends(get_feed_client)],
    start_date: StartDate = None,
    end_date: EndDate = None,
) -> CollectOut:
    start = start_date or default_date_range()[0]
    end = end_date or default_date_range(start)[1]
    try:
        result = collect_feed(db, client, start, end)
    except InvalidDateRangeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except NasaApiError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return CollectOut.model_validate(result, from_attributes=True)
