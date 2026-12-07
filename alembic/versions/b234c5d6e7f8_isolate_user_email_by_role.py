"""isolate user email by role

Revision ID: b234c5d6e7f8
Revises: 79f200cb6914
Create Date: 2026-12-07 16:40:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "b234c5d6e7f8"
down_revision: Union[str, None] = "79f200cb6914"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=False)
    op.create_unique_constraint("uq_users_email_role", "users", ["email", "role"])


def downgrade() -> None:
    op.drop_constraint("uq_users_email_role", "users", type_="unique")
    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)
