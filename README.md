# AI Chat Backend - Django + Ollama

Django REST API backend for the AI Chat application. Converts natural language to SQL queries using Ollama (Llama 3), executes them safely, and streams responses.

## Requirements

- **Python** >= 3.8
- **MySQL** server running
- **Ollama** with `llama3` model pulled and running

## Tech Stack

| Package                        | Purpose                          |
|--------------------------------|----------------------------------|
| django                         | Web framework                    |
| djangorestframework            | REST API                         |
| djangorestframework-simplejwt  | JWT authentication               |
| django-cors-headers            | CORS for frontend                |
| pymysql                        | MySQL database driver            |
| requests                       | HTTP client for Ollama API       |

## Setup & Run

### 1. Clone and enter the directory
```bash
cd Backend
```

### 2. Create virtual environment
```bash
# Windows
python -m venv venv
venv\Scripts\activate

# Mac/Linux
python3 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure database
Edit `backend/settings.py` and update the `DATABASES` section:
```python
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': 'your_database_name',
        'USER': 'your_mysql_user',
        'PASSWORD': 'your_mysql_password',
        'HOST': 'localhost',
        'PORT': '3306',
    }
}
```

### 5. Make sure Ollama is running
```bash
# Pull the model (if not already done)
ollama pull llama3

# Ollama should be running at http://localhost:11434
ollama serve
```

### 6. Run migrations
```bash
python manage.py migrate
```

### 7. Create superuser (optional, for admin panel)
```bash
python manage.py createsuperuser
```

### 8. Start the server
```bash
python manage.py runserver
```

Server runs at http://localhost:8000/

## API Endpoints

### Auth
| Method | Endpoint           | Description              |
|--------|--------------------|--------------------------|
| POST   | /api/register/     | Register new user        |
| POST   | /api/token/        | Login (get JWT tokens)   |
| POST   | /api/token/refresh/| Refresh access token     |
| GET    | /api/me/           | Get current user info    |

### Conversations
| Method | Endpoint                       | Description                |
|--------|--------------------------------|----------------------------|
| GET    | /api/conversations/            | List user's conversations  |
| POST   | /api/conversations/            | Create new conversation    |
| GET    | /api/conversations/{id}/       | Get conversation + messages|
| DELETE | /api/conversations/{id}/       | Delete conversation        |

### Chat
| Method | Endpoint           | Description                      |
|--------|--------------------|----------------------------------|
| POST   | /api/chat/stream/  | Send message, get streaming reply|

### Schema
| Method | Endpoint              | Description                    |
|--------|-----------------------|--------------------------------|
| GET    | /api/schema/          | Get DB schema (cached)         |
| GET    | /api/schema/?refresh=true | Force refresh schema cache |

## How it works

1. **User sends a question** via `/api/chat/stream/`
2. **Schema is fetched** from MySQL (cached after first fetch)
3. **LLM generates SQL** from question + schema + last 3-4 chat messages
4. **SQL is validated** - only SELECT queries allowed (INSERT/UPDATE/DELETE/DROP blocked)
5. **SQL is executed** against MySQL
6. **LLM generates answer** from query results (streamed token by token)
7. If data is chart-worthy, LLM includes chart JSON in the response
8. **Messages saved** to conversation table in DB

## SSE Stream Format

The `/api/chat/stream/` endpoint returns Server-Sent Events:

```
data: {"type": "status", "content": "Generating query..."}
data: {"type": "sql", "content": "SELECT * FROM states"}
data: {"type": "status", "content": "Executing query..."}
data: {"type": "status", "content": "Generating answer..."}
data: {"type": "content", "content": "Based"}
data: {"type": "content", "content": " on"}
data: {"type": "content", "content": " the"}
...
data: {"type": "done", "sql": "SELECT ...", "chart": {...}, "query_result": [...], "conversation_id": 1}
```

## Project Structure

```
Backend/
├── manage.py
├── requirements.txt
├── backend/
│   ├── __init__.py          # PyMySQL init
│   ├── pymysql_init.py      # PyMySQL as MySQLdb
│   ├── settings.py          # Django settings (DB, JWT, CORS, Ollama)
│   ├── urls.py              # Root URL config
│   └── wsgi.py
├── api/
│   ├── models.py            # Conversation, Message models
│   ├── serializers.py       # DRF serializers
│   ├── views.py             # Auth, conversations, chat stream views
│   ├── urls.py              # API URL routes
│   ├── schema.py            # DB schema fetcher + cache
│   ├── llm.py               # Ollama integration (SQL gen + answer stream)
│   └── sql_executor.py      # Safe SQL executor (SELECT only)
```

## Database Tables (Your Telecom Data)

The app auto-detects your schema. Expected tables:
- **state** - id, state_name
- **circle** (district) - linked to state via foreign key
- **span** - linked to circle
- **port** - linked to span
- **ticket** - main ticket table, linked to relevant tables

Django's own tables (auto-created by migrations):
- **auth_user** - Django's built-in user table (used for JWT auth)
- **api_conversation** - Chat conversations per user
- **api_message** - Messages within conversations

## Security

- Only SELECT queries can be executed (INSERT/UPDATE/DELETE/DROP all blocked)
- SQL is validated before execution with keyword blocking
- JWT tokens required for all API calls (except register & login)
- CORS restricted to frontend origins
