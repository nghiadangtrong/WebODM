# AGENTS.md - WebODM Agent Guidelines

## Overview
WebODM is a Django-based aerial imagery processing platform with React frontend. This file provides guidelines for agents working on this codebase.

---

## Build, Lint, and Test Commands

### Python/Django Tests
```bash
# Run all Python/Django tests
python manage.py test

# Run specific app tests
python manage.py test app
python manage.py test nodeodm

# Run a specific test file
python manage.py test app.tests.test_api

# Run a specific test class
python manage.py test app.tests.test_api.TestApi

# Run a specific test method
python manage.py test app.tests.test_api.TestApi.test_projects_and_tasks
```

### JavaScript/React Tests (Jest)
```bash
# Run all JS tests
npm test        # Runs Python test for UI mocks first, then jest
npm run qtest   # Runs jest only

# Jest is configured in jest.config.js with tests in app/static/app/js/
```

### Frontend Build
```bash
# Install dependencies
npm install

# Development build (with hot reload)
webpack --mode development

# Production build
webpack --mode production
```

### Development Server
```bash
# Start dev environment (recommended)
./webodm.sh start --dev

# Docker (production)
docker compose up -d

# Manual setup
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

---

## Code Style Guidelines

### Python/Django

**Imports**
- Standard library first, then third-party, then local
- Group by: stdlib, third-party, Django, local app
- Use absolute imports from project root
```python
import os
import logging

import redis
from django.db import models

from app.models import Project
from nodeodm.models import ProcessingNode
```

**Naming Conventions**
- Classes: `PascalCase` (e.g., `Task`, `ProjectViewSet`)
- Functions/methods: `snake_case` (e.g., `process_task`, `get_object`)
- Constants: `UPPER_SNAKE_CASE` (e.g., `MAX_UPLOAD_SIZE`)
- Private methods: prefix with `_` (e.g., `_cleanup()`)

**Types**
- Use type hints for new code: `def func(arg: str) -> bool:`
- Django model fields use explicit field types
- DRF serializers handle JSON serialization

**Error Handling**
- Use custom exceptions for domain errors (e.g., `TaskInterruptedException`)
- DRF views return appropriate HTTP status codes
- Celery tasks use try/except with logging
```python
try:
    task.process()
except TaskInterruptedException:
    logger.info("Task interrupted")
except Exception as e:
    logger.error(f"Task failed: {e}")
    raise
```

**Django Patterns**
- All test classes should inherit from `BootTestCase` (see `app/tests/classes.py`)
- Use `django-guardian` for object-level permissions
- API views use DRF `ViewSet` classes with nested routers
- Models use `uuid` as primary key for public objects

### React/JavaScript

**Components**
- React 16 class components with mixins
- Use `.jsx` extension for components
- Tests use Enzyme with adapter React 16

**Naming**
- Components: `PascalCase` (e.g., `Dashboard.jsx`)
- Regular files: `camelCase` (e.g., `utils.js`)
- CSS/SCSS: `kebab-case` (e.g., `main-styles.scss`)

**Testing**
- Jest configuration in `jest.config.js`
- Mock files in `app/static/app/js/tests/mocks/`
- Setup files in `app/static/app/js/tests/setup/`

---

## Project-Specific Conventions

### Task State Machine
- All task lifecycle transitions go through `Task.process()` method
- Never modify task status directly — set `pending_action` and let the worker handle it
- Actions: `CANCEL=1`, `REMOVE=2`, `RESTART=3`, `RESIZE=4`, `IMPORT=5`, `COMPACT=6`

### Redis Locks
- Processing uses Redis `getset` locks with 5s heartbeat
- See `worker/tasks.py` for lock implementation

### API Patterns
- Nested DRF routers: `/api/projects/<pk>/tasks/`
- All views use `ObjectPermissionsFilter`
- Chunked uploads via `dzchunkindex`/`dzuuid` params

### Settings
- Override settings in `webodm/settings_override.py` or `webodm/local_settings.py`
- Never modify `settings.py` directly

### Plugins
- Base class: `app/plugins/plugin_base.py`
- Core plugins in `coreplugins/`, user plugins in `app/media/plugins/`
- Hooks defined in `app/plugins/signals.py`

### Security
- Auth: Session + Basic + JWT (6h expiry)
- Object permissions via `django-guardian`
- Public sharing uses UUID-based `public_id` — never expose integer PKs in URLs
- Quota enforcement in `worker/tasks.py:check_quotas()`

---

## Key Files Reference

| Purpose | Path |
|---------|------|
| Task model & state machine | `app/models/task.py` |
| API viewsets | `app/api/tasks.py`, `app/api/projects.py` |
| Celery worker tasks | `worker/tasks.py` |
| Celery beat schedule | `worker/celery.py` |
| Plugin base class | `app/plugins/plugin_base.py` |
| Plugin signals | `app/plugins/signals.py` |
| NodeODM integration | `nodeodm/models.py` |
| Boot/initialization | `app/boot.py` |
| URL routing | `app/urls.py`, `app/api/urls.py` |
| Docker services | `docker-compose.yml` |
| Test base classes | `app/tests/classes.py` |
| Settings | `webodm/settings.py` |

---

## Tech Stack

- **Backend:** Django 2.2 + DRF 3.13, PostgreSQL/PostGIS, Celery 4.4 + Redis, Gunicorn
- **Frontend:** React 16, Webpack 5, Leaflet 1.3, Potree (3D), SASS
- **Processing:** NodeODM via PyODM REST client, rasterio, GDAL
- **Infrastructure:** Docker Compose (db, broker, webapp, worker)
