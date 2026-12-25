"""People."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "person",
        sa.Column("id", sa.Uuid, server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("email", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("login_id", sa.Text),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("disabled_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("id", name="person_pkey"),
        sa.UniqueConstraint("email", name="person_email_key"),
        sa.UniqueConstraint("login_id", name="person_login_id_key"),
        schema="brainy",
    )

    # The service role owns nothing, and gets only what the service does.
    op.execute("GRANT USAGE ON SCHEMA brainy TO brainy_app")
    op.execute("GRANT SELECT ON brainy.alembic_version TO brainy_app")
    op.execute("GRANT SELECT, INSERT ON brainy.person TO brainy_app")
    op.execute("GRANT UPDATE (login_id, disabled_at) ON brainy.person TO brainy_app")


def downgrade() -> None:
    op.drop_table("person", schema="brainy")
