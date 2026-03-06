"""
Safe SQL executor - only allows SELECT queries.
"""
import re
from django.db import connection


BLOCKED_KEYWORDS = [
    'INSERT', 'UPDATE', 'DELETE', 'DROP', 'ALTER', 'CREATE', 'TRUNCATE',
    'REPLACE', 'GRANT', 'REVOKE', 'EXEC', 'EXECUTE', 'CALL',
    'INTO OUTFILE', 'INTO DUMPFILE', 'LOAD_FILE',
]


def validate_sql(sql):
    """Validate that SQL is a SELECT-only query. Returns (is_valid, error_message)."""
    if not sql or sql.strip().upper() == 'NO_SQL':
        return False, "Could not generate a valid SQL query for this question."

    cleaned = re.sub(r'--.*$', '', sql, flags=re.MULTILINE)  # Remove comments
    cleaned = re.sub(r'/\*.*?\*/', '', cleaned, flags=re.DOTALL)  # Remove block comments
    cleaned = cleaned.strip().upper()

    if not cleaned.startswith('SELECT'):
        return False, "Only SELECT queries are allowed."

    for keyword in BLOCKED_KEYWORDS:
        pattern = r'\b' + keyword.replace(' ', r'\s+') + r'\b'
        if re.search(pattern, cleaned):
            return False, f"Query contains blocked keyword: {keyword}"

    return True, None


def execute_select(sql):
    """Execute a SELECT query and return results as list of dicts."""
    is_valid, error = validate_sql(sql)
    if not is_valid:
        raise ValueError(error)

    with connection.cursor() as cursor:
        cursor.execute(sql)
        columns = [col[0] for col in cursor.description]
        rows = cursor.fetchall()

    results = []
    for row in rows:
        row_dict = {}
        for i, col in enumerate(columns):
            val = row[i]
            # Convert non-serializable types to string
            if hasattr(val, 'isoformat'):
                val = val.isoformat()
            elif isinstance(val, bytes):
                val = val.decode('utf-8', errors='replace')
            row_dict[col] = val
        results.append(row_dict)

    return results, columns
