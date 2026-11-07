"""initial schema

Revision ID: 001_initial
Revises:
Create Date: 2026-11-06
"""

from alembic import op

from app.db import Base
from app import models  # noqa: F401

revision = "001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())
