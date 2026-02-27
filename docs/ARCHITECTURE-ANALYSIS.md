# WebODM - Architecture Analysis & Flowcharts

## Mục lục
- [1. Tổng quan hệ thống](#1-tổng-quan-hệ-thống)
- [2. Kiến trúc tổng thể](#2-kiến-trúc-tổng-thể)
- [3. Task Lifecycle - Luồng xử lý chính](#3-task-lifecycle---luồng-xử-lý-chính)
- [4. Plugin Architecture](#4-plugin-architecture)
- [5. Database Entity Relationships](#5-database-entity-relationships)
- [6. Celery Worker & Periodic Tasks](#6-celery-worker--periodic-tasks)
- [7. Chi tiết từng thành phần](#7-chi-tiết-từng-thành-phần)

---

## 1. Tổng quan hệ thống

**WebODM** (v3.0.1) là nền tảng mã nguồn mở, cấp thương mại để xử lý ảnh drone. Tạo bản đồ orthophoto có tọa độ địa lý, point cloud, mô hình độ cao (DSM/DTM), và mô hình 3D có texture từ ảnh chụp trên không. License: AGPL-3.0.

### Tech Stack

| Layer | Technology |
|-------|-----------|
| **Backend** | Django 2.2.27, Django REST Framework 3.13.1, Gunicorn 23.0 |
| **Database** | PostgreSQL + PostGIS |
| **Message Broker** | Redis 7.0.10 (broker + cache) |
| **Task Queue** | Celery 4.4.0 + Celery Beat |
| **Frontend** | React 16.4, Webpack 5.89, Leaflet 1.3.1, Potree, SASS |
| **Processing Engine** | NodeODM (OpenDroneMap) via PyODM 1.5.11 REST client |
| **GIS Libraries** | rasterio 1.3.10, GDAL, Pillow 8.3.2, numpy/scipy |
| **Infrastructure** | Docker Compose |

### Django Settings

- **INSTALLED_APPS:** `django.contrib.gis`, `django_filters`, `guardian`, `rest_framework`, `rest_framework_nested`, `drf_yasg`, `webpack_loader`, `corsheaders`, `colorfield`, `imagekit`, `codemirror2`, `app`, `nodeodm`
- **Database:** PostGIS (`django.contrib.gis.db.backends.postgis`)
- **Auth backends:** Django ModelBackend + `guardian.backends.ObjectPermissionBackend` + `app.auth.backends.ExternalBackend`
- **REST Framework:** Session + Basic + JWT auth, `DjangoObjectPermissions`, `ObjectPermissionsFilter`, PageNumberPagination (10/page)

---

## 2. Kiến trúc tổng thể

```mermaid
graph TB
    subgraph Browser["🌐 Browser (React Frontend)"]
        direction TB
        MainApp["main.jsx<br/>Login / Welcome"]
        Dashboard["Dashboard.jsx<br/>Project & Task Manager"]
        MapView["MapView.jsx<br/>Leaflet Map Viewer"]
        ModelView["ModelView.jsx<br/>Potree 3D Viewer"]
    end

    subgraph DockerStack["🐳 Docker Compose Stack"]
        subgraph WebApp["webapp (Django + Gunicorn :8000)"]
            direction TB
            DjangoViews["Django Views<br/>(app/views/)"]
            RESTAPI["REST API<br/>(app/api/)"]
            PluginSystem["Plugin System<br/>(app/plugins/)"]
            Models["Django Models<br/>(app/models/)"]
            Signals["Plugin Signals"]
        end

        subgraph Worker["worker (Celery)"]
            direction TB
            CeleryBeat["Celery Beat<br/>(Periodic Tasks)"]
            ProcessTask["process_task()<br/>Main Worker"]
            ExportTasks["export_raster()<br/>export_pointcloud()"]
            CleanupTasks["cleanup_tasks()<br/>cleanup_projects()<br/>check_quotas()"]
        end

        DB[("PostgreSQL<br/>+ PostGIS")]
        Redis[("Redis<br/>Broker + Cache")]
    end

    subgraph External["⚙️ Processing"]
        NodeODM["NodeODM Server<br/>(OpenDroneMap Engine)"]
        PyODM["PyODM Client<br/>(REST API)"]
    end

    subgraph Storage["💾 Storage"]
        Media["app/media/<br/>project/PID/task/TID/"]
        Assets["Orthophoto, DSM, DTM<br/>Point Cloud, 3D Model"]
    end

    Browser -->|HTTP/WS| WebApp
    DjangoViews --> Models
    RESTAPI --> Models
    Models --> DB
    Worker --> Redis
    WebApp --> Redis
    ProcessTask -->|PyODM| NodeODM
    NodeODM -->|all.zip| ProcessTask
    ProcessTask --> Assets
    RESTAPI -->|rio-tiler| Assets
    CeleryBeat --> ProcessTask
    CeleryBeat --> CleanupTasks
    PluginSystem --> Signals
    Models --> Media

    style Browser fill:#e1f5fe,stroke:#0288d1
    style WebApp fill:#fff3e0,stroke:#f57c00
    style Worker fill:#f3e5f5,stroke:#7b1fa2
    style External fill:#e8f5e9,stroke:#388e3c
    style Storage fill:#fce4ec,stroke:#c62828
```

### Mô tả các thành phần

| Service | Image | Chức năng | Port |
|---------|-------|-----------|------|
| **db** | `opendronemap/webodm_db` | PostgreSQL/PostGIS database | 5432 (internal) |
| **broker** | `redis:7.0.10` | Redis message broker + cache | 6379 (internal) |
| **webapp** | `opendronemap/webodm_webapp` | Django + Gunicorn web server | `${WO_PORT}:8000` |
| **worker** | `opendronemap/webodm_webapp` | Celery worker (cùng image, khác entrypoint) | — |

**Thứ tự khởi động:** db → broker → worker → webapp. Webapp đợi cả Postgres và Redis sẵn sàng qua `wait-for-postgres.sh` và `wait-for-it.sh`.

**NodeODM** KHÔNG bao gồm mặc định — thêm qua `docker-compose.nodeodm.yml` (hoặc các variant GPU). Có thêm docker-compose files cho: SSL, IPv6, MicMac nodes, GPU (NVIDIA/Intel), CPU/memory-constrained workers.

---

## 3. Task Lifecycle - Luồng xử lý chính

```mermaid
flowchart TD
    Start(["User uploads drone images"]) --> CreateTask["POST /api/projects/PK/tasks/<br/>partial=true"]
    CreateTask --> Upload["POST .../tasks/TID/upload/<br/>Chunked image upload × N"]
    Upload --> Commit["POST .../tasks/TID/commit/<br/>partial=false"]
    Commit --> Trigger["process_task.delay(task_id)<br/>→ Celery Queue"]

    Trigger --> AcquireLock{"Acquire Redis<br/>distributed lock?"}
    AcquireLock -->|No| Wait["Wait / Skip"]
    AcquireLock -->|Yes| CheckPending{"pending_action?"}

    CheckPending -->|RESIZE| Resize["resize_images()<br/>resize_gcp()"]
    CheckPending -->|IMPORT| Import["handle_import()<br/>Copy from URL"]
    CheckPending -->|CANCEL| Cancel["Cancel on NodeODM<br/>status = CANCELED"]
    CheckPending -->|REMOVE| Remove["Delete task files<br/>Remove from DB"]
    CheckPending -->|None| CheckNode{"Processing<br/>node assigned?"}

    Resize --> CheckNode
    Import --> CheckNode

    CheckNode -->|No + auto=true| FindNode["find_best_available_node()<br/>Select least-busy node"]
    CheckNode -->|Yes| CheckUUID{"Has NodeODM<br/>UUID?"}
    FindNode --> CheckUUID

    CheckUUID -->|No| UploadToNode["Upload images to NodeODM<br/>via PyODM REST API"]
    UploadToNode --> SaveUUID["Save UUID<br/>status = RUNNING"]

    CheckUUID -->|Yes| PollStatus["get_task_info(uuid)<br/>Poll NodeODM status"]

    PollStatus --> StatusCheck{"NodeODM<br/>status?"}
    StatusCheck -->|QUEUED| UpdateQueue["Update queue position<br/>Wait for next poll"]
    StatusCheck -->|RUNNING| UpdateProgress["Update running_progress<br/>Update console output"]
    StatusCheck -->|FAILED| TaskFailed["status = FAILED<br/>Emit task_failed signal"]
    StatusCheck -->|CANCELED| TaskCanceled["status = CANCELED"]
    StatusCheck -->|COMPLETED| Download["Download all.zip<br/>from NodeODM<br/>(parallel, with retries)"]

    UpdateQueue --> End1(["Return - Celery Beat<br/>re-triggers in ~5s"])
    UpdateProgress --> End1
    SaveUUID --> End1

    Download --> Extract["extract_assets_and_complete()"]
    Extract --> COG["Assure Cloud Optimized<br/>GeoTIFF (COG)"]
    COG --> Extent["Populate extent geometries<br/>(orthophoto, DSM, DTM)"]
    Extent --> EPT["Generate Entwine<br/>Point Tiles (EPT)"]
    EPT --> Finalize["Update available_assets<br/>EPSG, bands, file size"]
    Finalize --> Complete["status = COMPLETED<br/>Emit task_completed signal"]

    Complete --> ViewResults(["User views results"])
    ViewResults --> MapTiles["GET .../orthophoto/tiles/z/x/y<br/>Leaflet Map (rio-tiler)"]
    ViewResults --> View3D["GET .../3d/scene<br/>Potree Point Cloud + GLB"]
    ViewResults --> DownloadAssets["GET .../download/asset<br/>Orthophoto, DSM, DTM, etc."]

    style Start fill:#c8e6c9,stroke:#2e7d32
    style Complete fill:#c8e6c9,stroke:#2e7d32
    style TaskFailed fill:#ffcdd2,stroke:#c62828
    style TaskCanceled fill:#fff9c4,stroke:#f9a825
    style ViewResults fill:#bbdefb,stroke:#1565c0
    style End1 fill:#e0e0e0,stroke:#616161
```

### Chi tiết luồng Task.process()

`Task.process()` trong `app/models/task.py` là **state machine** lõi (~300 dòng), được Celery worker gọi lặp lại:

1. **Kiểm tra pending_action**: RESIZE → resize ảnh + GCP | IMPORT → copy từ URL | CANCEL/REMOVE/RESTART/COMPACT
2. **Auto-assign node**: Nếu `auto_processing_node=True` và chưa có node → `find_best_available_node()` chọn node ít task nhất
3. **Upload lên NodeODM**: Nếu chưa có UUID → upload ảnh qua PyODM → nhận UUID
4. **Poll trạng thái**: `get_task_info(uuid)` → cập nhật status, console output, running_progress
5. **Download kết quả**: Khi COMPLETED → download `all.zip` (parallel, có retry)
6. **Post-processing**: Extract → COG conversion → populate extents → generate EPT → cập nhật available_assets

### Pending Actions (`app/pending_actions.py`)

| Constant | Value | Mô tả |
|----------|-------|--------|
| `CANCEL` | 1 | Hủy task đang xử lý |
| `REMOVE` | 2 | Xóa task và files |
| `RESTART` | 3 | Khởi động lại task |
| `RESIZE` | 4 | Resize ảnh trước khi xử lý |
| `IMPORT` | 5 | Import task từ URL |
| `COMPACT` | 6 | Nén/compact task assets |

---

## 4. Plugin Architecture

```mermaid
flowchart LR
    subgraph Plugins["Plugin System"]
        direction TB
        CorePlugins["coreplugins/<br/>20+ built-in plugins"]
        UserPlugins["app/media/plugins/<br/>Runtime-installed"]
        PluginBase["PluginBase<br/>(Abstract Class)"]
    end

    subgraph Hooks["Plugin Mount Points"]
        direction TB
        AppMount["app_mount_points()<br/>→ /plugins/name/path"]
        APIMount["api_mount_points()<br/>→ /api/plugins/name/path"]
        RootMount["root_mount_points()<br/>→ Custom root URLs"]
        JSFiles["include_js_files()<br/>include_css_files()"]
        MenuItem["main_menu()<br/>→ Sidebar items"]
    end

    subgraph SignalHooks["Plugin Signals"]
        direction TB
        TaskCompleted["task_completed"]
        TaskFailed["task_failed"]
        TaskRemoving["task_removing"]
        TaskRemoved["task_removed"]
        TaskResizing["task_resizing_images"]
        TaskDuplicated["task_duplicated"]
        NodeRemoved["processing_node_removed"]
    end

    subgraph DataStores["Plugin Data"]
        direction TB
        UserStore["get_user_data_store(user)"]
        GlobalStore["get_global_data_store()"]
        PluginDatum[("PluginDatum Model<br/>Key-Value Storage")]
    end

    PluginBase --> Hooks
    PluginBase --> SignalHooks
    PluginBase --> DataStores
    CorePlugins --> PluginBase
    UserPlugins --> PluginBase
    UserStore --> PluginDatum
    GlobalStore --> PluginDatum

    style Plugins fill:#e8f5e9,stroke:#388e3c
    style Hooks fill:#fff3e0,stroke:#f57c00
    style SignalHooks fill:#e3f2fd,stroke:#1565c0
    style DataStores fill:#fce4ec,stroke:#c62828
```

### Cấu trúc Plugin

Mỗi plugin gồm: `__init__.py`, `plugin.py` (subclass `PluginBase`), `manifest.json`

**PluginBase** (`app/plugins/plugin_base.py`) cung cấp:
- **Lifecycle**: `register()`, `enable()`, `disable()`
- **Auto-dependency install**: `check_requirements()` — pip install từ `requirements.txt` riêng
- **Mount points**: Đăng ký custom views/API endpoints
- **Frontend**: Auto-webpack build cho JS/CSS
- **Data stores**: Key-value storage per-user hoặc global
- **Menu**: Thêm items vào sidebar

### Core Plugins (20+)

| Plugin | Chức năng |
|--------|-----------|
| `measure` | Đo khoảng cách, diện tích trên bản đồ |
| `contours` | Tạo đường đồng mức |
| `cesiumion` | Export lên Cesium Ion |
| `lightning` | Lightning Network processing |
| `fullscreen` | Chế độ toàn màn hình |
| `gpslocation` | Hiển thị vị trí GPS |
| `cloudimport` | Import từ cloud storage |
| `dronedb` | Tích hợp DroneDB |
| `diagnostic` | Chẩn đoán hệ thống |
| `objdetect` | Phát hiện đối tượng |
| `openaerialmap` | Chia sẻ lên OpenAerialMap |
| `projects-charts` | Biểu đồ dự án |
| `shortlinks` / `editshortlinks` | Tạo/sửa short links |
| `tasknotification` | Thông báo task |

### Plugin Initialization (Boot)

`init_plugins()` → `build_plugins()` (npm install, webpack build) → `sync_plugin_db()` (DB ↔ filesystem) → `register_plugins()` (gọi `register()` trên tất cả active plugins)

---

## 5. Database Entity Relationships

```mermaid
erDiagram
    User ||--o{ Project : owns
    User ||--|| Profile : has
    Project ||--o{ Task : contains
    Task }o--o| ProcessingNode : "processed by"
    Task }o--o| Preset : "uses options from"
    Plugin ||--o{ PluginDatum : stores
    Setting ||--|| Theme : references

    User {
        int id PK
        string username
        string email
    }
    Profile {
        int id PK
        int user_id FK
        int quota
        string cluster_id
    }
    Project {
        int id PK
        int owner_id FK
        string name
        string description
        bool public
        uuid public_id
        string tags
    }
    Task {
        uuid id PK
        int project_id FK
        int processing_node_id FK
        int status
        int pending_action
        string options
        float running_progress
        float upload_progress
        int images_count
        string name
        uuid uuid
        int size
        bool public
        bool auto_processing_node
        geometry orthophoto_extent
        geometry dsm_extent
        geometry dtm_extent
        string available_assets
        int epsg
    }
    ProcessingNode {
        int id PK
        string hostname
        int port
        string token
        string api_version
        int queue_count
        string engine
        string engine_version
        int max_images
        string label
    }
    Preset {
        int id PK
        int owner_id FK
        string name
        string options
        bool system
    }
    Plugin {
        int id PK
        string name
        bool enabled
    }
    PluginDatum {
        int id PK
        int plugin_id FK
        int user_id FK
        string key
        string value
    }
    Setting {
        int id PK
        string app_name
        string app_logo
        int theme_id FK
    }
    Theme {
        int id PK
        string name
        string primary_color
        string secondary_color
        string tertiary_color
    }
```

### Mô tả Models

| Model | File | Chức năng |
|-------|------|-----------|
| **Project** | `app/models/project.py` | Container cho tasks. Có `owner` (FK to User), `name`, `description`, `tags`, `public`/`public_edit`, `public_id` (UUID). Guardian permissions per-user. |
| **Task** | `app/models/task.py` | Core model (1601 dòng). UUID PK. Chứa processing state, options, extent GeometryFields, progress fields. |
| **ProcessingNode** | `nodeodm/models.py` | NodeODM server. `hostname`, `port`, `token`, `queue_count`, `available_options`, `max_images`, `engine`. |
| **Preset** | `app/models/preset.py` | Tập options xử lý định sẵn (VD: "3D Model", "Fast Orthophoto", "Multispectral"). 10 built-in presets. |
| **Profile** | `app/models/profile.py` | User profile (quota, cluster_id). Auto-created via `post_save` signal trên User. |
| **Plugin** | `app/models/plugin.py` | Plugin registry (name + enabled flag). |
| **PluginDatum** | `app/models/plugin_datum.py` | Key-value storage cho plugin data. |
| **Setting** | `app/models/setting.py` | App-level settings (name, logo, theme). |
| **Theme** | `app/models/theme.py` | UI theme/CSS customization. |

---

## 6. Celery Worker & Periodic Tasks

```mermaid
flowchart TB
    subgraph CeleryBeat["Celery Beat - Periodic Tasks"]
        direction LR
        T1["update_nodes_info<br/>every 30s"]
        T2["process_pending_tasks<br/>every 5s"]
        T3["cleanup_projects<br/>every 60s"]
        T4["cleanup_tasks<br/>every 1h"]
        T5["cleanup_tmp_directory<br/>every 1h"]
        T6["cleanup_cache_directory<br/>every 6h"]
        T7["check_quotas<br/>every 1h"]
    end

    T1 --> NodePoll["Poll all ProcessingNode<br/>Update queue_count, status"]
    T2 --> ScanTasks{"Scan DB for tasks<br/>needing processing"}

    ScanTasks -->|"auto_node + no node"| AssignNode["Auto-assign<br/>processing node"]
    ScanTasks -->|"status in QUEUED/RUNNING"| PollNode["Poll NodeODM<br/>for updates"]
    ScanTasks -->|"has pending_action"| ExecAction["Execute<br/>pending action"]

    AssignNode --> ProcessCall["process_task.delay()"]
    PollNode --> ProcessCall
    ExecAction --> ProcessCall

    ProcessCall --> Lock{"Redis Lock<br/>acquired?"}
    Lock -->|Yes| TaskProcess["Task.process()<br/>State machine"]
    Lock -->|No| Skip["Skip - Already<br/>being processed"]

    T3 --> DeleteProjects["Delete projects<br/>with deleting=True"]
    T4 --> DeleteStale["Delete partial tasks<br/>older than 72h"]
    T5 --> CleanTmp["Delete temp files<br/>older than 24h"]
    T6 --> CleanCache["Delete cached exports<br/>older than 30 days"]
    T7 --> QuotaCheck["Check user disk quotas<br/>Delete oldest tasks if exceeded"]

    style CeleryBeat fill:#f3e5f5,stroke:#7b1fa2
    style TaskProcess fill:#fff3e0,stroke:#f57c00
    style Skip fill:#e0e0e0,stroke:#9e9e9e
```

### Chi tiết Celery

**Config:** `worker/celery.py` — Celery app tên `'tasks'`, config từ Django settings. Broker và result backend đều dùng Redis.

**Redis Distributed Locks:** `process_task` dùng Redis `getset` lock với heartbeat 5s (expire sau 30s im lặng → giả định OOM crash).

### Periodic Tasks

| Task | Interval | Chức năng |
|------|----------|-----------|
| `update_nodes_info` | 30s | Poll NodeODM nodes để cập nhật status/queue |
| `process_pending_tasks` | 5s | Tìm tasks cần xử lý và trigger `process_task` |
| `cleanup_projects` | 60s | Xóa projects đánh dấu `deleting=True` |
| `cleanup_tasks` | 1h | Xóa partial tasks cũ hơn 72h |
| `cleanup_tmp_directory` | 1h | Xóa temp files cũ hơn 24h |
| `cleanup_cache_directory` | 6h | Xóa cached assets cũ hơn 30 ngày |
| `check_quotas` | 1h | Kiểm tra disk quota per-user, xóa tasks cũ nhất nếu vượt quota |

### Worker Tasks khác

- `export_raster` / `export_pointcloud` — Export async với progress reporting
- `check_quotas` — Enforce disk quota, xóa oldest tasks khi vượt

---

## 7. Chi tiết từng thành phần

### 7.1 URL Routing

**Root** (`webodm/urls.py`): Include `app.urls`, Django auth URLs, admin, Swagger/ReDoc.

**App** (`app/urls.py`):
- `/` → index (redirect to dashboard or login)
- `/dashboard/` → React Dashboard
- `/map/project/<pk>/task/<pk>/` → Map view
- `/3d/project/<pk>/task/<pk>/` → 3D model viewer
- `/public/...` → Public sharing routes
- `/api/` → REST API (`app/api/urls.py`)
- `/plugins/<name>/...` → Plugin view handler

### 7.2 API Endpoints (`app/api/urls.py`)

Dùng `rest_framework_nested` routers:

| Endpoint | ViewSet | Chức năng |
|----------|---------|-----------|
| `/api/projects/` | `ProjectViewSet` | CRUD projects, permissions, duplicate |
| `/api/projects/<pk>/tasks/` | `TaskViewSet` (nested) | CRUD tasks, cancel/restart/remove/compact/commit/upload/duplicate |
| `/api/processingnodes/` | `ProcessingNodeViewSet` | CRUD processing nodes |
| `/api/presets/` | `PresetViewSet` | Processing presets |
| `/api/admin/users/`, `groups/`, `profiles/` | Admin ViewSets | User management |
| `/api/.../tiles.json` | `TileJson` | Map tile metadata |
| `/api/.../tiles/<z>/<x>/<y>` | `Tiles` | Raster tile serving (rio-tiler) |
| `/api/.../export` | `Export` | Raster/pointcloud export |
| `/api/.../download/<asset>` | `TaskDownloads` | Asset downloads |
| `/api/.../3d/scene` | `Scene` | Potree 3D scene data |
| `/api/token-auth/` | JWT obtain | Authentication |
| `/api/workers/check/<id>`, `get/<id>` | `CheckTask`, `GetTaskResult` | Celery task status polling |

### 7.3 Frontend Architecture

**5 Webpack entry points** (mỗi cái là React app riêng):
- **main** → `app/static/app/js/main.jsx` — Login, welcome pages
- **Console** → `Console.jsx` — Processing console output
- **Dashboard** → `Dashboard.jsx` — Project/task management SPA
- **MapView** → `MapView.jsx` — Leaflet-based map viewer
- **ModelView** → `ModelView.jsx` — 3D model viewer (Potree)

**Output:** `app/static/app/bundles/[name]-[hash].js`, tích hợp qua `django-webpack-loader`.

**Frontend Libraries:** React 16, React Router 4, Leaflet 1.3.1, d3 v3, proj4, shpjs, file-saver, qrcode.react, fbemitter, clipboard, tween.js. jQuery và THREE.js là external globals.

### 7.4 NodeODM Integration

**ProcessingNode model** (`nodeodm/models.py`) đại diện cho remote NodeODM server.

Dùng **PyODM** (`pyodm` library) làm REST client:
- `api_client()` → `pyodm.Node(hostname, port, token)`
- `process_new_task(images, name, options, callback)` → upload ảnh, nhận UUID
- `get_task_info(uuid)` → poll status, output, progress
- `download_task_assets(uuid, destination)` → download `all.zip` (parallel)
- `cancel_task()`, `remove_task()`, `restart_task()`
- `update_node_info()` → refresh queue count, options, engine version

**Auto-assignment:** `ProcessingNode.find_best_available_node(user)`:
- Lọc nodes user có quyền `view_processingnode`
- Lọc theo `last_refreshed` trong `NODE_OFFLINE_MINUTES` (5 phút)
- Sắp xếp theo `queue_count` tăng dần, chọn node đầu tiên

**Status Codes** (`nodeodm/status_codes.py`): `QUEUED=10, RUNNING=20, FAILED=30, COMPLETED=40, CANCELED=50`

### 7.5 Authentication & Security

- **Authentication methods:** Session (cookie), Basic Auth, JWT tokens (6h expiry), JWT via query string, External auth endpoint
- **Object permissions:** `django-guardian` — per-user/group permissions trên Projects (`view_project`, `add_project`, `change_project`, `delete_project`)
- **Task permissions:** Kế thừa từ Project. API kiểm tra `check_project_perms()` trên parent project. Exception: public tasks (`task.public=True`) cho phép anonymous `retrieve`.
- **Processing node permissions:** Per-node `view_processingnode` (assigned to default group)
- **Quota system:** Per-user disk quota trong `Profile.quota` (MB). Vượt quota → grace period → auto-delete oldest tasks.
- **Public sharing:** Tasks và projects có `public` + `public_edit` flags + `public_id` UUID cho sharing links
- **Không bao giờ expose integer PKs** trong public URLs — dùng UUID-based `public_id`.

### 7.6 Boot Sequence (`app/boot.py`)

1. Tạo default group + permissions
2. Tạo system presets (10 built-in: "3D Model", "Fast Orthophoto", "Multispectral", etc.)
3. Tạo default theme
4. Initialize plugins (`init_plugins()`)
5. Trigger node info update

---

## 8. Key Files Reference

| Mục đích | Đường dẫn |
|----------|-----------|
| Task model & state machine | `app/models/task.py` |
| API viewsets | `app/api/tasks.py`, `app/api/projects.py` |
| Celery worker tasks | `worker/tasks.py` |
| Celery beat schedule | `worker/celery.py` |
| Plugin base class | `app/plugins/plugin_base.py` |
| Plugin signals | `app/plugins/signals.py` |
| Plugin initialization | `app/plugins/functions.py` |
| NodeODM integration | `nodeodm/models.py` |
| Boot/initialization | `app/boot.py` |
| URL routing | `app/urls.py`, `app/api/urls.py` |
| Django settings | `webodm/settings.py` |
| Docker services | `docker-compose.yml` |
| Webpack config | `webpack.config.js` |
| COG conversion | `app/cogeo.py` |
| Pending actions | `app/pending_actions.py` |
| Test base classes | `app/tests/classes.py` |

---

## 9. Notable Patterns & Conventions

1. **Task as state machine:** `Task.process()` là monolithic state machine (~300 dòng). Worker gọi lặp lại; mỗi lần gọi đẩy task tiến thêm một bước.

2. **Redis distributed locking:** Cả `process_task` và `get_safe_textured_model` dùng Redis `getset` lock với heartbeat/expiry để ngăn concurrent processing.

3. **Deferred asset compression:** Large assets (VD: `textured_model.zip`, `all.zip`) được tạo on-the-fly dưới dạng zip stream (`ZipStream`) thay vì pre-compress trên disk.

4. **COG assurance:** Tất cả GeoTIFF outputs đều auto-convert sang Cloud Optimized GeoTIFF để phục vụ tiles hiệu quả.

5. **Plugin isolation:** Mỗi plugin có `site-packages` riêng, requirements được install per-plugin với MD5 tracking để tránh reinstall.

6. **Chunked uploads:** Hỗ trợ Dropzone.js-style chunked file uploads với byte-offset reassembly.

7. **Image resize pipeline:** Optional pre-processing step resize ảnh (giữ EXIF) và cập nhật GCP coordinates tỷ lệ.

8. **Dual scheduling:** Celery Beat cho periodic housekeeping + ad-hoc `process_task.delay()` cho immediate processing. NodeODM communication là REST-based qua PyODM.

9. **Settings override:** Hỗ trợ `local_settings.py` và `settings_override.py` cho deployment customization.

10. **Never modify task status directly** — luôn set `pending_action` và để worker xử lý.
