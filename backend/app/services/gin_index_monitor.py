"""GIN index monitoring and degradation control for working_papers.parsed_data.

Requirements: Req 5 (advanced-query-enhancements-p1p2)
Design: D3 — 启动时检查 pg_stat_progress_create_index → 全局 INDEX_BUILDING flag

This module provides:
1. Startup check: queries pg_stat_progress_create_index to detect if the GIN index
   is still being built (CREATE INDEX CONCURRENTLY in progress)
2. Global flag INDEX_BUILDING that controls query path degradation
"""
import logging

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# ─── Global state ────────────────────────────────────────────────────────────

INDEX_BUILDING: bool = False
"""Global flag: True when the GIN index is still being built.
When True, queries should degrade to sequential scan and add X-Index-Status=building header."""

INDEX_NAME = "idx_wp_parsed_data_gin"
TABLE_NAME = "working_paper"



async def check_index_building_status(db: AsyncSession) -> bool:
    """Check if the GIN index is currently being built via pg_stat_progress_create_index.

    Called at application startup to set the global INDEX_BUILDING flag.
    Also checks if the index exists and is valid.

    Returns:
        True if index is currently building, False otherwise.
    """
    global INDEX_BUILDING

    try:
        # Check if there's an active CREATE INDEX operation for our table
        result = await db.execute(
            sa.text(
                """
                SELECT 1
                FROM pg_stat_progress_create_index p
                JOIN pg_class c ON c.oid = p.relid
                WHERE c.relname = :table_name
                LIMIT 1
                """
            ),
            {"table_name": TABLE_NAME},
        )
        row = result.fetchone()
        if row:
            INDEX_BUILDING = True
            logger.warning(
                "GIN index %s on %s is currently being built (CREATE INDEX CONCURRENTLY in progress). "
                "Queries will degrade to sequential scan.",
                INDEX_NAME,
                TABLE_NAME,
            )
            return True

        # Also check if the index exists but is not yet valid (partially built)
        result = await db.execute(
            sa.text(
                """
                SELECT i.indisvalid
                FROM pg_index i
                JOIN pg_class c ON c.oid = i.indexrelid
                WHERE c.relname = :index_name
                """
            ),
            {"index_name": INDEX_NAME},
        )
        row = result.fetchone()
        if row is None:
            # Index doesn't exist at all
            INDEX_BUILDING = True
            logger.warning(
                "GIN index %s does not exist on %s. Queries will degrade to sequential scan.",
                INDEX_NAME,
                TABLE_NAME,
            )
            return True
        elif not row[0]:
            # Index exists but is invalid (failed CONCURRENTLY)
            INDEX_BUILDING = True
            logger.warning(
                "GIN index %s exists but is INVALID. Queries will degrade to sequential scan.",
                INDEX_NAME,
            )
            return True

        # Index exists and is valid
        INDEX_BUILDING = False
        logger.info("GIN index %s is ready and valid.", INDEX_NAME)
        return False

    except Exception as e:
        # If we can't check (e.g., SQLite in tests), assume not building
        logger.debug("Could not check index building status (likely non-PG): %s", e)
        INDEX_BUILDING = False
        return False


def is_index_building() -> bool:
    """Thread-safe read of the INDEX_BUILDING flag."""
    return INDEX_BUILDING


def set_index_building(value: bool) -> None:
    """Explicitly set the INDEX_BUILDING flag (for testing or manual override)."""
    global INDEX_BUILDING
    INDEX_BUILDING = value
