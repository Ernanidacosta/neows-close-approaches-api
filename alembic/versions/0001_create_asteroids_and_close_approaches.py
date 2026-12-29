"""create asteroids and close_approaches

Revision ID: 0001
Revises:
Create Date: 2026-12-29

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "asteroids",
        sa.Column("neo_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("absolute_magnitude_h", sa.Numeric(), nullable=True),
        sa.Column("diameter_min_m", sa.Numeric(), nullable=True),
        sa.Column("diameter_max_m", sa.Numeric(), nullable=True),
        sa.Column("is_potentially_hazardous", sa.Boolean(), nullable=False),
        sa.Column("nasa_jpl_url", sa.String(length=512), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "diameter_min_m >= 0", name=op.f("ck_asteroids_diameter_min_non_negative")
        ),
        sa.CheckConstraint(
            "diameter_max_m >= diameter_min_m", name=op.f("ck_asteroids_diameter_range_valid")
        ),
        sa.PrimaryKeyConstraint("neo_id", name=op.f("pk_asteroids")),
    )
    op.create_index(
        op.f("ix_asteroids_is_potentially_hazardous"),
        "asteroids",
        ["is_potentially_hazardous"],
    )

    op.create_table(
        "close_approaches",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("neo_id", sa.String(length=32), nullable=False),
        sa.Column("approach_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("velocity_km_s", sa.Numeric(), nullable=False),
        sa.Column("miss_distance_km", sa.Numeric(), nullable=False),
        sa.Column("miss_distance_lunar", sa.Numeric(), nullable=False),
        sa.Column("orbiting_body", sa.String(length=32), nullable=False),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "velocity_km_s >= 0", name=op.f("ck_close_approaches_velocity_non_negative")
        ),
        sa.CheckConstraint(
            "miss_distance_km >= 0",
            name=op.f("ck_close_approaches_miss_distance_km_non_negative"),
        ),
        sa.CheckConstraint(
            "miss_distance_lunar >= 0",
            name=op.f("ck_close_approaches_miss_distance_lunar_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["neo_id"],
            ["asteroids.neo_id"],
            name=op.f("fk_close_approaches_neo_id_asteroids"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_close_approaches")),
        sa.UniqueConstraint(
            "neo_id", "approach_at", name=op.f("uq_close_approaches_neo_id_approach_at")
        ),
    )
    op.create_index(op.f("ix_close_approaches_approach_at"), "close_approaches", ["approach_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_close_approaches_approach_at"), table_name="close_approaches")
    op.drop_table("close_approaches")
    op.drop_index(op.f("ix_asteroids_is_potentially_hazardous"), table_name="asteroids")
    op.drop_table("asteroids")
