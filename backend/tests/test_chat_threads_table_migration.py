"""The ``chat_threads`` table keeps the columns older versions of the app added to it, and
the migration that adds them runs safely on an existing database. Nothing reads or writes
the table any more; its rows are the person's stored data and stay.
"""
import os
import tempfile

import aiosqlite
import pytest

from database import db
from database.sqlite import SQLiteDatabase


class TestSchemaEvolution:
    """Tests for safe schema evolution (ALTER TABLE on existing DB).

    Validates: Requirement 37.1
    """

    @pytest.mark.asyncio
    async def test_project_id_column_exists(self):
        """The chat_threads table has a project_id column."""
        async with aiosqlite.connect(str(db.db_path)) as conn:
            cursor = await conn.execute("PRAGMA table_info(chat_threads)")
            columns = await cursor.fetchall()
            column_names = [col[1] for col in columns]

        assert "project_id" in column_names

    @pytest.mark.asyncio
    async def test_context_version_column_exists(self):
        """The chat_threads table has a context_version column."""
        async with aiosqlite.connect(str(db.db_path)) as conn:
            cursor = await conn.execute("PRAGMA table_info(chat_threads)")
            columns = await cursor.fetchall()
            column_names = [col[1] for col in columns]

        assert "context_version" in column_names

    @pytest.mark.asyncio
    async def test_project_id_index_exists(self):
        """An index on chat_threads.project_id exists."""
        async with aiosqlite.connect(str(db.db_path)) as conn:
            cursor = await conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='chat_threads'"
            )
            indexes = await cursor.fetchall()
            index_names = [idx[0] for idx in indexes]

        assert "idx_chat_threads_project_id" in index_names

    @pytest.mark.asyncio
    async def test_migration_on_existing_db(self):
        """Schema migration safely adds columns to an existing DB without errors.

        Creates a fresh SQLiteDatabase, initializes it (which runs migrations),
        and verifies the columns exist.

        Validates: Requirement 37.1
        """
        fd, tmp_path = tempfile.mkstemp(suffix=".db", prefix="migration_test_")
        os.close(fd)

        try:
            fresh_db = SQLiteDatabase(db_path=tmp_path)
            await fresh_db.initialize()

            # Verify columns exist after initialization
            async with aiosqlite.connect(tmp_path) as conn:
                cursor = await conn.execute("PRAGMA table_info(chat_threads)")
                columns = await cursor.fetchall()
                column_names = [col[1] for col in columns]

            assert "project_id" in column_names
            assert "context_version" in column_names

            # Re-initialize should be idempotent (no errors)
            fresh_db._initialized = False
            await fresh_db.initialize()
        finally:
            os.unlink(tmp_path)
