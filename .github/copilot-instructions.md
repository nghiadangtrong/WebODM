# WebODM - Project Guidelines

## Tech Stack
- **Backend:** Django 2.2 + DRF 3.13, PostgreSQL/PostGIS, Celery 4.4 + Redis, Gunicorn
- **Frontend:** React 16, Webpack 5, Leaflet 1.3, Potree (3D), SASS
- **Processing:** NodeODM via PyODM REST client, rasterio, GDAL
- **Infrastructure:** Docker Compose (db, broker, webapp, worker)

## Architecture
- **Core model:** `Task` ([app/models/task.py](app/models/task.py)) — UUID PK, state machine in `process()` method (~300 lines). Called repeatedly by Celery worker to advance state.
- **Hierarchy:** User → Project → Task → ProcessingNode. Tasks inherit permissions from parent Project via `django-guardian`.
- **Plugin system:** `PluginBase` in [app/plugins/plugin_base.py](app/plugins/plugin_base.py). Core plugins in `coreplugins/`, user plugins in `app/media/plugins/`. Hooks: mount points, signals, data stores.
- **5 webpack entry points:** `main.jsx` (login), `Dashboard.jsx`, `MapView.jsx`, `ModelView.jsx`, `Console.jsx` in `app/static/app/js/`.

## Build and Test
```bash
# Docker (production)
docker compose up -d
# Dev mode
./devenv.sh                          # Start dev environment
pip install -r requirements.txt      # Python deps
npm install && webpack --mode development  # Frontend build
python manage.py test app nodeodm    # Run all tests
python manage.py test app.tests.test_api  # API tests only
```

## Project Conventions
- **Task state machine:** `Task.process()` handles all lifecycle transitions. Never modify task status directly — set `pending_action` and let the worker handle it. Actions: CANCEL=1, REMOVE=2, RESTART=3, RESIZE=4, IMPORT=5, COMPACT=6.
- **Redis distributed locks:** `process_task` uses Redis `getset` locks with 5s heartbeat. See [worker/tasks.py](worker/tasks.py).
- **API patterns:** Nested DRF routers — tasks nested under projects (`/api/projects/<pk>/tasks/`). All views use `ObjectPermissionsFilter`.
- **Chunked uploads:** Dropzone.js-style via `dzchunkindex`/`dzuuid` params on `POST .../upload/`.
- **COG assurance:** All GeoTIFF outputs auto-converted to Cloud Optimized GeoTIFF. See [app/cogeo.py](app/cogeo.py).
- **Settings override:** Use `webodm/settings_override.py` or `webodm/local_settings.py` — never modify `settings.py` directly.

## Key Files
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

## Security
- Auth: Session + Basic + JWT (6h expiry). External auth via `ExternalBackend`.
- Object-level permissions via `django-guardian` on Projects and ProcessingNodes.
- Quota enforcement in `worker/tasks.py:check_quotas()` — auto-deletes oldest tasks when exceeded.
- Public sharing uses UUID-based `public_id` fields — never expose integer PKs in public URLs.
