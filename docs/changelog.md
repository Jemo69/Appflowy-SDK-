# Changelog

## 0.2.0 (unreleased)

### Features

- Extended `ViewLayout` to layouts 5-8 (`TIMELINE`, `FILE`, `GALLERY`, `WHITEBOARD`); folder and database parsers tolerate unknown future layouts.
- New `AppFlowy.resolve_view()` returning a typed `ResolvedView` (`ViewKind`: `DOCUMENT`, `DATABASE_VIEW`, `DATABASE`, `CHAT`, `UNKNOWN`); `get_workspace_folder()` stamps `database_id` onto database views (opt out with `enrich_databases=False`).
- `get_collab` / `get_collab_json` accept `collab_type` as ordinal or name (`normalize_collab_type`); `get_collab_json` retries once on server code-1008 type mismatches.
- `encoded_collab` accepts `str | list[int]` with a shared `collab_to_bytes()` helper.
- `CollabJsonResponse` accepts `payload` / `collab` / `document` shapes via `resolved_collab`.
- `QuickNotes` accepts the server's `quick_notes` key (legacy `items` alias, single source of truth).
- Shipped PEP 561 `py.typed` marker; new exports: `CollabResponse`, `CollabJsonResponse`, `PageCollab`, `QuickNote`, `QuickNotes`, `ResolvedView`, `ViewKind`, `normalize_collab_type`.

### Fixes

- Bodyless GET requests no longer send `Content-Type: application/json` (fixes collab EOF 400s); `publish_page` / `unpublish_page` consistently send an empty JSON body.
- Request-side `layout` validation rejects unknown ordinals (fail fast); response parsing stays tolerant.
- `__init__.__version__` synced with `pyproject.toml` on dispatch publishes.

## 0.1.3 (2026-05-18)

### Features

- Added document-related endpoints for collabs, pages, quick notes, search, publishing, and imports.
- Added new Pydantic models and typed response wrappers for the document APIs.
- Added tests covering the new document endpoints.

### Fixes

- Accepted string values for the `Role` enum.
- Updated the README with the new document APIs and corrected import examples.

##  0.1.2 (2026-03-30)

- GitHub Actions release workflow
- Fixed broken PyPI release

## 0.1.0 (2026-03-30)

Initial release with full AppFlowy Cloud REST API coverage.

### Features

- **Authentication**: Password login, token refresh, OAuth 2.0 token exchange
- **Workspaces**: List workspaces, get folder structure with depth control
- **Databases**: List databases, get field schemas
- **Rows**: List row IDs, get row details, create rows, upsert rows, get updated rows
- **Models**: 28 Pydantic v2 models with strict type annotations
- **Enums**: `IconType`, `ViewLayout`, `Role` enums with named values
- **Errors**: 7 typed exception classes with proper hierarchy
- **Type Safety**: Full type annotations on all public methods
- **Context Manager**: `with` statement support for resource cleanup

### Bug Fixes

- Fixed `login` and `refresh_token` being nested functions inside `__init__`
- Fixed `tokenstore.py` broken import path
- Fixed exception handling order (specific before general)
- Fixed empty `consontant.py` (missing `BASE_URL`)
- Fixed overly permissive type hints (`str | None | Any`)


