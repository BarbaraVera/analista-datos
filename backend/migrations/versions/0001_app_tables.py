"""Tablas de la aplicación: mensajes respondidos, feedback y ejemplos candidatos.

Revision ID: 0001
Revises:
Create Date: 2026-12-09
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE app.messages (
            id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            conversation_id     text,
            question            text NOT NULL,
            standalone_question text,
            sql                 text,
            answer              text,
            status              text NOT NULL,
            row_count           integer,
            attempts            integer NOT NULL DEFAULT 0,
            input_tokens        integer NOT NULL DEFAULT 0,
            output_tokens       integer NOT NULL DEFAULT 0,
            latency_ms          integer,
            created_at          timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX messages_conversation_idx ON app.messages (conversation_id);

        CREATE TABLE app.feedback (
            id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            message_id uuid NOT NULL UNIQUE REFERENCES app.messages (id) ON DELETE CASCADE,
            rating     smallint NOT NULL CHECK (rating IN (-1, 1)),
            comment    text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );

        -- Respuestas que pueden convertirse en ejemplos del RAG tras revisión humana.
        CREATE TABLE app.example_candidates (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            message_id  uuid UNIQUE REFERENCES app.messages (id) ON DELETE SET NULL,
            question    text NOT NULL,
            sql         text,
            source      text NOT NULL CHECK (source IN ('thumbs_up', 'thumbs_down', 'manual')),
            comment     text,
            status      text NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'approved', 'rejected')),
            created_at  timestamptz NOT NULL DEFAULT now(),
            reviewed_at timestamptz
        );
        CREATE INDEX example_candidates_status_idx ON app.example_candidates (status);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS app.example_candidates;
        DROP TABLE IF EXISTS app.feedback;
        DROP TABLE IF EXISTS app.messages;
        """
    )
