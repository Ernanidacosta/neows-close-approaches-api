"""Schemas de resposta da API.

O banco guarda NUMERIC (exato); na API os valores saem como números JSON (float).
"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AsteroidSummary(ORMModel):
    neo_id: str = Field(
        description="Identificador do objeto na NASA (SPK-ID).", examples=["3542519"]
    )
    name: str = Field(examples=["(2010 PK9)"])
    is_potentially_hazardous: bool = Field(
        description="Classificado pela NASA como potencialmente perigoso (PHA)."
    )
    absolute_magnitude_h: float | None = Field(
        description="Magnitude absoluta (H). Quanto menor, maior o objeto."
    )
    diameter_min_m: float | None = Field(description="Diâmetro mínimo estimado, em metros.")
    diameter_max_m: float | None = Field(description="Diâmetro máximo estimado, em metros.")
    nasa_jpl_url: str | None = Field(description="Página do objeto no JPL Small-Body Database.")


class CloseApproachBase(ORMModel):
    id: int
    approach_at: datetime = Field(description="Instante da maior aproximação (UTC).")
    velocity_km_s: float = Field(description="Velocidade relativa, em km/s.")
    miss_distance_km: float = Field(description="Distância de passagem, em km.")
    miss_distance_lunar: float = Field(
        description="Distância de passagem em distâncias lunares (1 LD ≈ 384.400 km)."
    )
    orbiting_body: str = Field(description="Corpo celeste de referência.", examples=["Earth"])
    collected_at: datetime = Field(description="Quando o registro foi coletado.")


class CloseApproachOut(CloseApproachBase):
    asteroid: AsteroidSummary


class CloseApproachPage(BaseModel):
    start_date: date = Field(description="Início do período consultado (dia UTC, inclusivo).")
    end_date: date = Field(description="Fim do período consultado (dia UTC, inclusivo).")
    total: int = Field(description="Total de registros que atendem aos filtros.")
    limit: int
    offset: int
    items: list[CloseApproachOut]


class AsteroidDetail(AsteroidSummary):
    created_at: datetime
    updated_at: datetime
    close_approaches: list[CloseApproachBase] = Field(
        description="Histórico de aproximações coletadas, em ordem cronológica."
    )


class CollectOut(BaseModel):
    start_date: date
    end_date: date
    asteroids_upserted: int = Field(description="Asteroides inseridos ou atualizados.")
    approaches_received: int = Field(description="Aproximações recebidas da NASA.")
    approaches_inserted: int = Field(
        description="Aproximações novas (as já existentes são ignoradas)."
    )


class HealthOut(BaseModel):
    status: str = Field(examples=["ok"])
    database: str = Field(examples=["ok"])


class ErrorOut(BaseModel):
    detail: str
