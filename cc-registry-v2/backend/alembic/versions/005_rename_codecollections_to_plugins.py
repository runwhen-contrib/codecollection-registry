"""rename codecollections to plugins

Renames the CodeCollection layer to Plugin at the database level:

    codecollections          -> plugins
    codecollection_versions  -> plugin_versions
    codecollection_metrics   -> plugin_metrics
    vector_codecollections   -> vector_plugins

and renames every ``codecollection_id`` FK column to ``plugin_id``, plus the
primary-key / foreign-key constraints and indexes that carried the old table
name.

Every step is guarded so the migration is idempotent and safe on both a fresh
database (where ``Base.metadata.create_all()`` already created the ``plugins``
tables) and the live database (where the legacy ``codecollections`` tables
still hold the data). ``run_migrations.py`` also defers ``create_all()`` when
it sees ``codecollections`` without ``plugins`` so this rename can run instead
of being short-circuited by an empty ``plugins`` table.

The ``codebundles`` / ``tasks`` / ``slis`` layer keeps its legacy names in this
pass — only the CodeCollection layer is renamed.

Revision ID: 005
Revises: 004
Create Date: 2026-12-15
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


# ---------------------------------------------------------------------------
# guarded helpers (pure SQL so the migration also renders under `--sql`)
# ---------------------------------------------------------------------------

def _rename_table(old: str, new: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF to_regclass('{old}') IS NOT NULL
               AND to_regclass('{new}') IS NULL THEN
                ALTER TABLE {old} RENAME TO {new};
            END IF;
        END $$;
        """
    )


def _rename_column(table: str, old_col: str, new_col: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = '{table}' AND column_name = '{old_col}'
            ) AND NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = '{table}' AND column_name = '{new_col}'
            ) THEN
                ALTER TABLE {table} RENAME COLUMN {old_col} TO {new_col};
            END IF;
        END $$;
        """
    )


def _rename_constraint(table: str, old: str, new: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = '{old}' AND conrelid = to_regclass('{table}')
            ) AND NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = '{new}'
            ) THEN
                ALTER TABLE {table} RENAME CONSTRAINT {old} TO {new};
            END IF;
        END $$;
        """
    )


def _rename_index(old: str, new: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF to_regclass('{old}') IS NOT NULL
               AND to_regclass('{new}') IS NULL THEN
                ALTER INDEX {old} RENAME TO {new};
            END IF;
        END $$;
        """
    )


def upgrade() -> None:
    # --- tables ---
    _rename_table("codecollections", "plugins")
    _rename_table("codecollection_versions", "plugin_versions")
    _rename_table("codecollection_metrics", "plugin_metrics")
    _rename_table("vector_codecollections", "vector_plugins")

    # --- foreign-key columns ---
    # codebundles is not renamed, only its FK column.
    _rename_column("codebundles", "codecollection_id", "plugin_id")
    _rename_column("plugin_versions", "codecollection_id", "plugin_id")
    _rename_column("codecollection_versions", "codecollection_id", "plugin_id")
    _rename_column("plugin_metrics", "codecollection_id", "plugin_id")
    _rename_column("codecollection_metrics", "codecollection_id", "plugin_id")

    # --- primary-key / foreign-key constraints carrying the old name ---
    _rename_constraint("plugins", "codecollections_pkey", "plugins_pkey")
    _rename_constraint("plugin_versions", "codecollection_versions_pkey", "plugin_versions_pkey")
    _rename_constraint("plugin_metrics", "codecollection_metrics_pkey", "plugin_metrics_pkey")
    _rename_constraint("vector_plugins", "vector_codecollections_pkey", "vector_plugins_pkey")

    _rename_constraint("codebundles", "codebundles_codecollection_id_fkey", "codebundles_plugin_id_fkey")
    _rename_constraint(
        "plugin_versions",
        "codecollection_versions_codecollection_id_fkey",
        "plugin_versions_plugin_id_fkey",
    )
    _rename_constraint(
        "plugin_metrics",
        "codecollection_metrics_codecollection_id_fkey",
        "plugin_metrics_plugin_id_fkey",
    )

    # --- indexes carrying the old name ---
    _rename_index("ix_codecollections_slug", "ix_plugins_slug")
    _rename_index("ix_codecollections_visibility", "ix_plugins_visibility")
    _rename_index("ix_codecollection_versions_version_name", "ix_plugin_versions_version_name")
    _rename_index("ix_codecollection_versions_image_tag", "ix_plugin_versions_image_tag")
    _rename_index("ix_ccv_collection_image_tag", "ix_ccv_plugin_image_tag")


def downgrade() -> None:
    # --- indexes carrying the new name ---
    _rename_index("ix_ccv_plugin_image_tag", "ix_ccv_collection_image_tag")
    _rename_index("ix_plugin_versions_image_tag", "ix_codecollection_versions_image_tag")
    _rename_index("ix_plugin_versions_version_name", "ix_codecollection_versions_version_name")
    _rename_index("ix_plugins_visibility", "ix_codecollections_visibility")
    _rename_index("ix_plugins_slug", "ix_codecollections_slug")

    # --- primary-key / foreign-key constraints ---
    _rename_constraint(
        "plugin_metrics",
        "plugin_metrics_plugin_id_fkey",
        "codecollection_metrics_codecollection_id_fkey",
    )
    _rename_constraint(
        "plugin_versions",
        "plugin_versions_plugin_id_fkey",
        "codecollection_versions_codecollection_id_fkey",
    )
    _rename_constraint("codebundles", "codebundles_plugin_id_fkey", "codebundles_codecollection_id_fkey")

    _rename_constraint("vector_plugins", "vector_plugins_pkey", "vector_codecollections_pkey")
    _rename_constraint("plugin_metrics", "plugin_metrics_pkey", "codecollection_metrics_pkey")
    _rename_constraint("plugin_versions", "plugin_versions_pkey", "codecollection_versions_pkey")
    _rename_constraint("plugins", "plugins_pkey", "codecollections_pkey")

    # --- foreign-key columns ---
    _rename_column("codecollection_metrics", "plugin_id", "codecollection_id")
    _rename_column("plugin_metrics", "plugin_id", "codecollection_id")
    _rename_column("codecollection_versions", "plugin_id", "codecollection_id")
    _rename_column("plugin_versions", "plugin_id", "codecollection_id")
    _rename_column("codebundles", "plugin_id", "codecollection_id")

    # --- tables ---
    _rename_table("vector_plugins", "vector_codecollections")
    _rename_table("plugin_metrics", "codecollection_metrics")
    _rename_table("plugin_versions", "codecollection_versions")
    _rename_table("plugins", "codecollections")
