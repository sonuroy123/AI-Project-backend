"""
Database schema fetcher with caching.
Fetches schema once, stores in memory + file cache.
"""
import json
import os
from django.db import connection
from django.conf import settings

_schema_cache = None
_CACHE_FILE = os.path.join(settings.BASE_DIR, '.schema_cache.json')


def get_schema(force_refresh=False):
    """Get database schema. Uses memory cache, then file cache, then fetches from DB."""
    global _schema_cache

    if not force_refresh and _schema_cache:
        return _schema_cache

    # Try file cache
    if not force_refresh and os.path.exists(_CACHE_FILE):
        try:
            with open(_CACHE_FILE, 'r') as f:
                _schema_cache = json.load(f)
            return _schema_cache
        except (json.JSONDecodeError, IOError):
            pass

    # Fetch from database
    _schema_cache = _fetch_schema_from_db()

    # Save to file cache
    try:
        with open(_CACHE_FILE, 'w') as f:
            json.dump(_schema_cache, f, indent=2)
    except IOError:
        pass

    return _schema_cache


def _fetch_schema_from_db():
    """Fetch all table structures and relationships from MySQL."""
    schema = {}
    db_name = settings.DATABASES['default']['NAME']

    with connection.cursor() as cursor:
        # Get all tables
        cursor.execute("SHOW TABLES")
        tables = [row[0] for row in cursor.fetchall()]

        for table in tables:
            # Get columns
            cursor.execute(f"DESCRIBE `{table}`")
            columns = []
            for row in cursor.fetchall():
                columns.append({
                    'name': row[0],
                    'type': row[1],
                    'null': row[2],
                    'key': row[3],
                    'default': str(row[4]) if row[4] is not None else None,
                })

            # Get foreign keys
            cursor.execute("""
                SELECT
                    COLUMN_NAME,
                    REFERENCED_TABLE_NAME,
                    REFERENCED_COLUMN_NAME
                FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
                WHERE TABLE_SCHEMA = %s
                AND TABLE_NAME = %s
                AND REFERENCED_TABLE_NAME IS NOT NULL
            """, [db_name, table])
            foreign_keys = []
            for row in cursor.fetchall():
                foreign_keys.append({
                    'column': row[0],
                    'references_table': row[1],
                    'references_column': row[2],
                })

            schema[table] = {
                'columns': columns,
                'foreign_keys': foreign_keys,
            }

    return schema


def schema_to_prompt_text(schema=None):
    """Convert schema dict to a readable text format for LLM prompt."""
    if schema is None:
        schema = get_schema()

    lines = ["DATABASE SCHEMA:", ""]
    for table, info in schema.items():
        lines.append(f"Table: {table}")
        lines.append("  Columns:")
        for col in info['columns']:
            pk = " [PRIMARY KEY]" if col['key'] == 'PRI' else ""
            nullable = " NULL" if col['null'] == 'YES' else " NOT NULL"
            lines.append(f"    - {col['name']} ({col['type']}){nullable}{pk}")

        if info['foreign_keys']:
            lines.append("  Foreign Keys:")
            for fk in info['foreign_keys']:
                lines.append(f"    - {fk['column']} -> {fk['references_table']}.{fk['references_column']}")

        lines.append("")

    return "\n".join(lines)
