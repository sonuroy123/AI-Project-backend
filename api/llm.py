"""
Ollama LLM integration for SQL generation and answer generation.
Supports streaming responses.
"""
import json
import re
import requests
from django.conf import settings


def _build_sql_prompt(schema_text, user_question, chat_history=None):
    """Build prompt for SQL generation."""
    history_context = ""
    if chat_history:
        history_context = "\nRECENT CONVERSATION (for context):\n"
        for msg in chat_history[-4:]:  # Last 3-4 messages for reference
            role = "User" if msg['role'] == 'user' else "Assistant"
            content = msg['content'][:300]
            history_context += f"{role}: {content}\n"
        history_context += "\n"

    return f"""You are a SQL expert for a telecom database. Your job is to convert user questions into MySQL SELECT queries.

RULES:
1. ONLY generate SELECT queries. Never generate INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, or any data-modifying query.
2. Always use proper table joins based on foreign keys.
3. Use backticks for table and column names.
4. Return ONLY the SQL query, nothing else. No explanations, no markdown.
5. If the question cannot be answered with a SELECT query, respond with: NO_SQL
6. Keep queries efficient - use appropriate WHERE clauses, LIMIT when needed.

{schema_text}
{history_context}
USER QUESTION: {user_question}

SQL QUERY:"""


def _build_answer_prompt(user_question, sql_query, query_result, chat_history=None):
    """Build prompt for natural language answer generation from query results."""
    history_context = ""
    if chat_history:
        history_context = "\nRECENT CONVERSATION:\n"
        for msg in chat_history[-4:]:
            role = "User" if msg['role'] == 'user' else "Assistant"
            content = msg['content'][:300]
            history_context += f"{role}: {content}\n"
        history_context += "\n"

    result_text = json.dumps(query_result[:50], indent=2, default=str) if query_result else "No results found."
    total_rows = len(query_result) if query_result else 0

    return f"""You are a helpful telecom data analyst assistant. Answer the user's question based on the database query results.

RULES:
1. Give a clear, concise answer in natural language.
2. Include relevant numbers and data from the results.
3. If the data can be represented as a chart/graph, include a JSON block in this EXACT format at the END of your response:
   ```chart
   {{"type": "bar|line|pie|area", "title": "Chart Title", "xKey": "column_for_x_axis", "yKey": "column_for_y_axis", "data": [array of objects from results, max 20 items]}}
   ```
4. Only include chart data when it makes visual sense (comparisons, trends, distributions).
5. Format large numbers with commas for readability.
{history_context}
USER QUESTION: {user_question}

SQL EXECUTED: {sql_query}

RESULTS ({total_rows} rows total, showing up to 50):
{result_text}

ANSWER:"""


def generate_sql(schema_text, user_question, chat_history=None):
    """Call Ollama to generate SQL from natural language."""
    prompt = _build_sql_prompt(schema_text, user_question, chat_history)

    response = requests.post(
        f"{settings.OLLAMA_BASE_URL}/api/generate",
        json={
            "model": settings.OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.1, "num_predict": 500},
        },
        timeout=60,
    )
    response.raise_for_status()
    result = response.json().get('response', '').strip()

    # Clean up the SQL
    result = result.replace('```sql', '').replace('```', '').strip()

    # Remove any trailing semicolons for safety
    result = result.rstrip(';').strip()

    return result


def stream_answer(user_question, sql_query, query_result, chat_history=None):
    """Stream answer generation from Ollama. Yields chunks of text."""
    prompt = _build_answer_prompt(user_question, sql_query, query_result, chat_history)

    response = requests.post(
        f"{settings.OLLAMA_BASE_URL}/api/generate",
        json={
            "model": settings.OLLAMA_MODEL,
            "prompt": prompt,
            "stream": True,
            "options": {"temperature": 0.7, "num_predict": 2000},
        },
        stream=True,
        timeout=120,
    )
    response.raise_for_status()

    for line in response.iter_lines():
        if line:
            try:
                data = json.loads(line)
                token = data.get('response', '')
                if token:
                    yield token
                if data.get('done', False):
                    break
            except json.JSONDecodeError:
                continue


def generate_answer_non_stream(user_question, sql_query, query_result, chat_history=None):
    """Non-streaming answer generation (fallback)."""
    prompt = _build_answer_prompt(user_question, sql_query, query_result, chat_history)

    response = requests.post(
        f"{settings.OLLAMA_BASE_URL}/api/generate",
        json={
            "model": settings.OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.7, "num_predict": 2000},
        },
        timeout=120,
    )
    response.raise_for_status()
    return response.json().get('response', '').strip()


def parse_chart_data(text):
    """Extract chart JSON from assistant response if present."""
    # Find ```chart ... ``` block and extract the JSON inside
    start_marker = '```chart'
    end_marker = '```'

    start_idx = text.find(start_marker)
    if start_idx == -1:
        return text, None

    json_start = text.find('{', start_idx)
    if json_start == -1:
        return text, None

    # Find matching closing brace by counting depth
    depth = 0
    json_end = -1
    for i in range(json_start, len(text)):
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                json_end = i + 1
                break

    if json_end == -1:
        return text, None

    # Find the closing ``` after the JSON
    block_end = text.find(end_marker, json_end)
    if block_end == -1:
        block_end = json_end
    else:
        block_end += len(end_marker)

    try:
        chart_json = text[json_start:json_end]
        chart = json.loads(chart_json)
        clean_text = (text[:start_idx] + text[block_end:]).strip()
        return clean_text, chart
    except json.JSONDecodeError:
        return text, None
