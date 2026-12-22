from __future__ import annotations

import logging
from pathlib import Path

import mysql.connector


log = logging.getLogger("etl.sql_runner")


def execute_sql_file(
    conn,
    sql_file: str | Path,
) -> None:
    """
    Execute a multi-statement SQL file using an existing
    MySQL connection.

    Features:
    - Supports multiple SQL statements.
    - Supports START TRANSACTION and COMMIT inside scripts.
    - Uses the existing connection and session.
    - Does not commit automatically.
    - Does not close the supplied connection.
    - Propagates execution errors to the caller.
    """

    sql_path = Path(sql_file).resolve()

    if not sql_path.exists():
        raise FileNotFoundError(
            f"SQL file not found: {sql_path}"
        )

    if sql_path.suffix.lower() != ".sql":
        raise ValueError(
            f"Expected a .sql file: {sql_path}"
        )

    sql_text = sql_path.read_text(
        encoding="utf-8-sig"
    )

    if not sql_text.strip():
        log.warning(
            "SQL file is empty: %s",
            sql_path.name
        )
        return

    # This runner supports ordinary SQL scripts,
    # not stored-procedure delimiter changes.
    for line_number, line in enumerate(
        sql_text.splitlines(),
        start=1
    ):
        if line.strip().upper().startswith("DELIMITER "):
            raise ValueError(
                f"DELIMITER directive found in "
                f"{sql_path.name}, line {line_number}. "
                "Stored-procedure scripts are not supported."
            )

    cursor = None

    try:

        cursor = conn.cursor()

        log.info(
            "Executing SQL script: %s",
            sql_path.name
        )

        cursor.execute(
            sql_text,
            map_results=True
        )

        statement_count = 0

        while True:

            statement_count += 1

            # Consume result rows when a statement
            # returns a result set.
            if cursor.description is not None:
                cursor.fetchall()

            if not cursor.nextset():
                break

        log.info(
            "SQL script executed successfully: %s "
            "(%s result sets/statements processed)",
            sql_path.name,
            statement_count
        )

    except mysql.connector.Error:

        log.exception(
            "MySQL error while executing SQL script: %s",
            sql_path.name
        )

        raise

    except Exception:

        log.exception(
            "Unexpected error while executing SQL script: %s",
            sql_path.name
        )

        raise

    finally:

        if cursor is not None:
            cursor.close()