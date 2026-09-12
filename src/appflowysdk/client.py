"""AppFlowy Cloud REST API client."""

from __future__ import annotations

import re
from datetime import datetime
from types import TracebackType
from typing import Any, Self

import httpx

from appflowysdk.constants import BASE_URL
from appflowysdk.exceptions import (
    APIError,
    AuthenticationError,
    LoginError,
    NetworkError,
    RefreshTokenError,
    ValidationError,
)
from appflowysdk.logger import logger
from appflowysdk.models import (
    AddDatabaseRowRequest,
    AppendBlockToPageParams,
    BatchCreateCollabParams,
    CollabDocStateParams,
    CollabJsonResponse,
    CollabJsonResponseWrapper,
    CollabResponse,
    CollabResponseWrapper,
    CreateCollabParams,
    CreateImportTask,
    CreateImportTaskResponse,
    CreateOrphanedViewParams,
    CreatePageParams,
    CreateQuickNoteParams,
    Database,
    DatabaseField,
    DatabaseFieldsResponse,
    DatabaseRow,
    DatabaseRowDetail,
    DatabaseRowDetailsResponse,
    DatabaseRowsResponse,
    DatabaseRowsUpdatedResponse,
    DatabaseRowUpdated,
    DatabasesResponse,
    DuplicatePageParams,
    FolderResponse,
    FolderView,
    ImportTaskResponse,
    PageCollab,
    PageCollabResponse,
    PageResponse,
    QuickNote,
    QuickNoteResponse,
    QuickNotes,
    QuickNotesResponse,
    ResolvedView,
    SearchDocumentResponseItem,
    SearchResponse,
    Token,
    TokenResponse,
    UpdateCollabWebParams,
    UpsertDatabaseRowRequest,
    ViewKind,
    ViewLayout,
    Workspace,
    WorkspacesResponse,
)
from appflowysdk.tokenstore import TokenStore

# Matches the server's type-mismatch detail, e.g.
# "stored=Database, requested=Document" (code 1008). Compiled once.
_STORED_TYPE_RE = re.compile(r"stored\s*=\s*([\w\- ]+)", re.IGNORECASE)

# Canonical collab_type ordinals. Lookup keys are separator-free lowercase
# (normalize_collab_type strips "_", "-", " "), covering every spelling
# the server has been observed to use.
_COLLAB_TYPE_BY_NAME = {
    "document": 0,
    "database": 1,
    "workspacedatabase": 2,
    "folder": 3,
    "databaserow": 4,
    "userawareness": 5,
}


def normalize_collab_type(value: int | str | None) -> int | None:
    """Normalize a collab type given as ordinal, name, or ``None``."""
    if value is None or isinstance(value, int):
        return value
    text = value.strip()
    if text.isdigit():
        return int(text)
    key = text.lower().replace("_", "").replace("-", "").replace(" ", "")
    if key in _COLLAB_TYPE_BY_NAME:
        return _COLLAB_TYPE_BY_NAME[key]
    raise ValueError(f"Unknown collab type: {value!r}")


class AppFlowy:
    """Type-safe Python SDK for the AppFlowy Cloud REST API."""

    def __init__(
        self,
        email: str | None = None,
        password: str | None = None,
        base_url: str = BASE_URL,
    ) -> None:
        self.email = email
        self.password = password
        self.base_url = base_url.rstrip("/")
        self.token_store = TokenStore()
        self._http_client = httpx.Client(timeout=30.0)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _headers(self, has_body: bool = True) -> dict[str, str]:
        headers: dict[str, str] = {
            "Accept": "application/json",
        }
        if has_body:
            headers["Content-Type"] = "application/json"
        access_token = self.token_store.get_access_token()
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        return headers

    def _handle_response(self, response: httpx.Response) -> dict[str, Any]:
        try:
            body: dict[str, Any] = response.json()
        except ValueError:
            raise APIError(
                "Failed to parse response body",
                status_code=response.status_code,
                body=response.text,
            ) from None

        if response.status_code >= 400:
            message = body.get("message", f"HTTP {response.status_code}")
            raise APIError(
                message=message,
                status_code=response.status_code,
                body=body,
            )

        return body

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        has_body = json_body is not None
        try:
            response = self._http_client.request(
                method=method,
                url=url,
                headers=self._headers(has_body=has_body),
                params=params,
                json=json_body,
            )
            return self._handle_response(response)
        except (APIError, AuthenticationError):
            raise
        except httpx.NetworkError as e:
            raise NetworkError(f"Network error: {e}") from e
        except httpx.TimeoutException as e:
            raise NetworkError(f"Request timed out: {e}") from e
        except Exception as e:
            raise APIError(f"Unexpected error: {e}") from e

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    def login(self) -> TokenResponse:
        """Authenticate with email and password.

        Returns:
            TokenResponse with access and refresh tokens.

        Raises:
            LoginError: If credentials are missing or login fails.
            NetworkError: If a network error occurs.
        """
        if not self.email or not self.password:
            raise LoginError("Email and password are required for login.")

        logger.info("Logging in as %s", self.email)
        try:
            body = self._request(
                "POST",
                "/gotrue/token?grant_type=password",
                json_body={
                    "email": self.email,
                    "password": self.password,
                },
            )
            token_response = TokenResponse(**body)
            self.token_store.set_token_store(
                Token(
                    access_token=token_response.access_token,
                    refresh_token=token_response.refresh_token,
                    expires_in=token_response.expires_in,
                )
            )
            logger.info("Login successful")
            return token_response
        except APIError as e:
            raise LoginError(
                f"Login failed: {e.message}",
                status_code=e.status_code,
                body=e.body,
            ) from e

    def refresh_token(self) -> TokenResponse:
        """Refresh the access token using the stored refresh token.

        Returns:
            TokenResponse with new access and refresh tokens.

        Raises:
            RefreshTokenError: If no refresh token is stored or refresh fails.
            NetworkError: If a network error occurs.
        """
        stored_refresh = self.token_store.get_refresh_token()
        if not stored_refresh:
            raise RefreshTokenError("No refresh token available. Please login first.")

        logger.info("Refreshing access token")
        try:
            body = self._request(
                "POST",
                "/gotrue/token?grant_type=refresh_token",
                json_body={"refresh_token": stored_refresh},
            )
            token_response = TokenResponse(**body)
            self.token_store.set_token_store(
                Token(
                    access_token=token_response.access_token,
                    refresh_token=token_response.refresh_token,
                    expires_in=token_response.expires_in,
                )
            )
            logger.info("Token refreshed successfully")
            return token_response
        except APIError as e:
            raise RefreshTokenError(
                f"Token refresh failed: {e.message}",
                status_code=e.status_code,
                body=e.body,
            ) from e

    def oauth_redirect_token(
        self,
        code: str,
        grant_type: str,
        *,
        client_id: str | None = None,
        client_secret: str | None = None,
        redirect_uri: str | None = None,
        code_verifier: str | None = None,
    ) -> TokenResponse:
        """Exchange an OAuth authorization code for tokens.

        Returns:
            TokenResponse with access and refresh tokens.
        """
        params: dict[str, Any] = {
            "code": code,
            "grant_type": grant_type,
        }
        if client_id is not None:
            params["client_id"] = client_id
        if client_secret is not None:
            params["client_secret"] = client_secret
        if redirect_uri is not None:
            params["redirect_uri"] = redirect_uri
        if code_verifier is not None:
            params["code_verifier"] = code_verifier

        logger.info("Exchanging OAuth code for token")
        body = self._request("GET", "/web-api/oauth-redirect/token", params=params)
        token_response = TokenResponse(**body)
        self.token_store.set_token_store(
            Token(
                access_token=token_response.access_token,
                refresh_token=token_response.refresh_token,
                expires_in=token_response.expires_in,
            )
        )
        return token_response

    # ------------------------------------------------------------------
    # Workspaces
    # ------------------------------------------------------------------

    def get_workspaces(
        self,
        *,
        include_member_count: bool | None = None,
        include_role: bool | None = None,
    ) -> list[Workspace]:
        """Retrieve all workspaces for the authenticated user."""
        params: dict[str, Any] = {}
        if include_member_count is not None:
            params["include_member_count"] = include_member_count
        if include_role is not None:
            params["include_role"] = include_role

        body = self._request("GET", "/api/workspace", params=params)
        response = WorkspacesResponse(**body)
        return response.data

    # ------------------------------------------------------------------
    # Workspace folder
    # ------------------------------------------------------------------

    def get_workspace_folder(
        self,
        workspace_id: str,
        *,
        depth: int | None = None,
        root_view_id: str | None = None,
        enrich_databases: bool = True,
    ) -> FolderView:
        """Retrieve the folder structure of a workspace.

        When ``enrich_databases`` is true (default), folder nodes that
        belong to a database are stamped with their ``database_id`` via one
        extra ``get_databases`` call. Pass ``False`` to skip that call.
        """
        params: dict[str, Any] = {}
        if depth is not None:
            params["depth"] = depth
        if root_view_id is not None:
            params["root_view_id"] = root_view_id

        body = self._request(
            "GET",
            f"/api/workspace/{workspace_id}/folder",
            params=params,
        )
        response = FolderResponse(**body)
        if response.data is None:
            raise APIError("Server returned null folder data")
        if enrich_databases:
            self._enrich_folder_with_database_ids(workspace_id, response.data)
        return response.data

    def _enrich_folder_with_database_ids(
        self,
        workspace_id: str,
        root: FolderView,
        databases: list[Database] | None = None,
    ) -> None:
        """Stamp ``database_id`` onto folder nodes (best effort, never raises)."""
        if databases is None:
            try:
                databases = self.get_databases(workspace_id)
            except Exception as e:  # noqa: BLE001 - enrichment is best-effort
                logger.warning("Folder database enrichment skipped: %s", e)
                return
        view_to_db: dict[str, str] = {}
        for db in databases:
            for view in db.views:
                view_to_db[view.view_id] = db.id
        if not view_to_db:
            return

        stack = [root]
        while stack:
            node = stack.pop()
            if node.view_id in view_to_db and not node.database_id:
                node.database_id = view_to_db[node.view_id]
            stack.extend(node.children)

    # ------------------------------------------------------------------
    # Databases
    # ------------------------------------------------------------------

    def get_databases(self, workspace_id: str) -> list[Database]:
        """Retrieve all databases in a workspace."""
        body = self._request(
            "GET",
            f"/api/workspace/{workspace_id}/database",
        )
        response = DatabasesResponse(**body)
        return response.data

    def get_database_fields(
        self,
        workspace_id: str,
        database_id: str,
    ) -> list[DatabaseField]:
        """Retrieve all fields in a database."""
        body = self._request(
            "GET",
            f"/api/workspace/{workspace_id}/database/{database_id}/fields",
        )
        response = DatabaseFieldsResponse(**body)
        return response.data

    # ------------------------------------------------------------------
    # Database rows
    # ------------------------------------------------------------------

    def get_database_row_ids(
        self,
        workspace_id: str,
        database_id: str,
    ) -> list[DatabaseRow]:
        """Retrieve all row IDs in a database."""
        body = self._request(
            "GET",
            f"/api/workspace/{workspace_id}/database/{database_id}/row",
        )
        response = DatabaseRowsResponse(**body)
        return response.data

    def create_database_row(
        self,
        workspace_id: str,
        database_id: str,
        *,
        cells: dict[str, Any] | None = None,
        document: str | None = None,
    ) -> str:
        """Create a new row in a database.

        Returns:
            UUID of the newly created row.
        """
        request = AddDatabaseRowRequest(
            cells=cells or {},
            document=document,
        )
        body = self._request(
            "POST",
            f"/api/workspace/{workspace_id}/database/{database_id}/row",
            json_body=request.model_dump(exclude_none=True),
        )
        return str(body.get("data", ""))

    def upsert_database_row(
        self,
        workspace_id: str,
        database_id: str,
        pre_hash: str,
        *,
        cells: dict[str, Any] | None = None,
        document: str | None = None,
    ) -> str:
        """Update or insert a row identified by ``pre_hash``.

        Returns:
            UUID of the created or updated row.
        """
        request = UpsertDatabaseRowRequest(
            pre_hash=pre_hash,
            cells=cells or {},
            document=document,
        )
        body = self._request(
            "PUT",
            f"/api/workspace/{workspace_id}/database/{database_id}/row",
            json_body=request.model_dump(exclude_none=True),
        )
        return str(body.get("data", ""))

    # ------------------------------------------------------------------
    # Row updates
    # ------------------------------------------------------------------

    def get_database_row_ids_updated(
        self,
        workspace_id: str,
        database_id: str,
        *,
        after: datetime | str | None = None,
    ) -> list[DatabaseRowUpdated]:
        """Retrieve row IDs updated after a given timestamp."""
        params: dict[str, Any] = {}
        if after is not None:
            params["after"] = (
                after.isoformat() if isinstance(after, datetime) else after
            )

        body = self._request(
            "GET",
            f"/api/workspace/{workspace_id}/database/{database_id}/row/updated",
            params=params,
        )
        response = DatabaseRowsUpdatedResponse(**body)
        return response.data

    # ------------------------------------------------------------------
    # Row details
    # ------------------------------------------------------------------

    def get_database_row_details(
        self,
        workspace_id: str,
        database_id: str,
        row_ids: list[str],
        *,
        with_doc: bool | None = None,
    ) -> list[DatabaseRowDetail]:
        """Retrieve detailed information for specific database rows.

        Raises:
            ValidationError: If no row IDs are provided.
        """
        if not row_ids:
            raise ValidationError("At least one row ID is required.")

        params: dict[str, Any] = {"ids": ",".join(row_ids)}
        if with_doc is not None:
            params["with_doc"] = with_doc

        body = self._request(
            "GET",
            f"/api/workspace/{workspace_id}/database/{database_id}/row/detail",
            params=params,
        )
        response = DatabaseRowDetailsResponse(**body)
        return response.data

    # ------------------------------------------------------------------
    # Document (Collab)
    # ------------------------------------------------------------------

    def create_collab(
        self,
        workspace_id: str,
        object_id: str,
        encoded_collab: str | list[int],
    ) -> None:
        """Create a new collab object."""
        request = CreateCollabParams(encoded_collab=encoded_collab)
        self._request(
            "POST",
            f"/api/workspace/{workspace_id}/collab/{object_id}",
            json_body=request.model_dump(),
        )

    def update_collab(
        self,
        workspace_id: str,
        object_id: str,
        encoded_collab: str | list[int],
    ) -> None:
        """Update an existing collab."""
        request = CreateCollabParams(encoded_collab=encoded_collab)
        self._request(
            "PUT",
            f"/api/workspace/{workspace_id}/collab/{object_id}",
            json_body=request.model_dump(),
        )

    def get_collab(
        self,
        workspace_id: str,
        object_id: str,
        collab_type: int | str | None = None,
    ) -> CollabResponse:
        """Retrieve encoded collab data.

        ``collab_type`` (0=Document, 1=Database, …) accepts an ordinal or a
        type name; ``None`` (default) omits the query parameter.
        """
        normalized = normalize_collab_type(collab_type)
        params: dict[str, Any] | None = None
        if normalized is not None:
            params = {"collab_type": normalized}
        body = self._request(
            "GET",
            f"/api/workspace/{workspace_id}/collab/{object_id}",
            params=params,
        )
        response = CollabResponseWrapper(**body)
        return response.data

    def get_collab_json(
        self,
        workspace_id: str,
        object_id: str,
        collab_type: int | str | None = 0,
    ) -> CollabJsonResponse:
        """Retrieve collab as JSON.

        Retries once with the server-indicated type when the cloud answers
        with a code-1008 type mismatch (``stored=X, requested=Y``).
        """
        requested = normalize_collab_type(collab_type)
        if requested is None:
            requested = 0
        try:
            body = self._request(
                "GET",
                f"/api/workspace/v1/{workspace_id}/collab/{object_id}/json",
                params={"collab_type": requested},
            )
        except APIError as e:
            actual = self._parse_collab_type_from_error(e)
            if actual is None or actual == requested:
                raise
            logger.info("Retrying collab JSON with server-indicated type %s", actual)
            body = self._request(
                "GET",
                f"/api/workspace/v1/{workspace_id}/collab/{object_id}/json",
                params={"collab_type": actual},
            )
        response = CollabJsonResponseWrapper(**body)
        return response.data

    @classmethod
    def _parse_collab_type_from_error(cls, error: APIError) -> int | None:
        """Parse the ``stored=<Type>`` hint from a code-1008 error.

        Returns ``None`` unless the error is an explicit type mismatch, so
        unrelated failures are never retried.
        """
        body = getattr(error, "body", None)
        if isinstance(body, dict):
            if body.get("code") != 1008:
                return None
            text = str(body.get("message", ""))
        else:
            text = str(body or error)
        match = _STORED_TYPE_RE.search(text)
        if not match:
            return None
        try:
            return normalize_collab_type(match.group(1))
        except ValueError:
            return None

    def batch_create_collab(
        self,
        workspace_id: str,
        collabs: dict[str, str | list[int]],
    ) -> None:
        """Bulk create collabs."""
        request = BatchCreateCollabParams(collabs=collabs)
        self._request(
            "POST",
            f"/api/workspace/{workspace_id}/batch/collab",
            json_body=request.model_dump(),
        )

    def full_sync_collab(
        self,
        workspace_id: str,
        object_id: str,
        doc_state: str,
    ) -> bytes:
        """Full document state sync. Returns binary data."""
        request = CollabDocStateParams(doc_state=doc_state)
        url = f"{self.base_url}/api/workspace/v1/{workspace_id}/collab/{object_id}/full-sync"
        response = self._http_client.post(
            url,
            headers=self._headers(),
            json=request.model_dump(),
        )
        if response.status_code >= 400:
            self._handle_response(response)
        return response.content

    def web_update_collab(
        self,
        workspace_id: str,
        object_id: str,
        update: str,
    ) -> None:
        """Push update from web client."""
        request = UpdateCollabWebParams(update=update)
        self._request(
            "POST",
            f"/api/workspace/v1/{workspace_id}/collab/{object_id}/web-update",
            json_body=request.model_dump(),
        )

    # ------------------------------------------------------------------
    # Page & View
    # ------------------------------------------------------------------

    def create_page(
        self,
        workspace_id: str,
        parent_view_id: str,
        layout: ViewLayout | int = ViewLayout.DOCUMENT,
        name: str | None = None,
        page_data: dict[str, Any] | None = None,
    ) -> FolderView:
        """Create a new document page."""
        request = CreatePageParams(
            parent_view_id=parent_view_id,
            layout=layout,
            name=name,
            page_data=page_data,
        )
        body = self._request(
            "POST",
            f"/api/workspace/{workspace_id}/page-view",
            json_body=request.model_dump(exclude_none=True),
        )
        response = PageResponse(**body)
        return response.data

    def get_page(
        self,
        workspace_id: str,
        view_id: str,
    ) -> PageCollab:
        """Get page data and metadata."""
        body = self._request(
            "GET",
            f"/api/workspace/{workspace_id}/page-view/{view_id}",
        )
        response = PageCollabResponse(**body)
        return response.data

    def append_page_blocks(
        self,
        workspace_id: str,
        view_id: str,
        blocks: list[dict[str, Any]],
    ) -> None:
        """Append blocks to a document."""
        request = AppendBlockToPageParams(blocks=blocks)
        self._request(
            "POST",
            f"/api/workspace/{workspace_id}/page-view/{view_id}/append-block",
            json_body=request.model_dump(),
        )

    def create_orphaned_view(
        self,
        workspace_id: str,
        layout: ViewLayout | int = ViewLayout.DOCUMENT,
        name: str | None = None,
    ) -> None:
        """Create a view without a parent."""
        request = CreateOrphanedViewParams(layout=layout, name=name)
        self._request(
            "POST",
            f"/api/workspace/{workspace_id}/orphaned-view",
            json_body=request.model_dump(exclude_none=True),
        )

    def duplicate_page(
        self,
        workspace_id: str,
        view_id: str,
        parent_view_id: str | None = None,
    ) -> None:
        """Duplicate an existing page."""
        request = DuplicatePageParams(parent_view_id=parent_view_id)
        self._request(
            "POST",
            f"/api/workspace/{workspace_id}/page-view/{view_id}/duplicate",
            json_body=request.model_dump(exclude_none=True),
        )

    # ------------------------------------------------------------------
    # View resolution
    # ------------------------------------------------------------------

    # Layouts that are views onto a parent database (no collab of their own).
    _DATABASE_VIEW_LAYOUTS = frozenset({1, 2, 3, 5, 6, 7})
    # Standalone layouts with their own collab object. WHITEBOARD (8) is a
    # full page type like DOCUMENT (0), not a database view.
    _DOCUMENT_LAYOUTS = frozenset({0, 8})

    @staticmethod
    def _layout_to_int(layout: ViewLayout | int | None) -> int | None:
        if layout is None:
            return None
        try:
            return int(layout)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _find_view_in_folder(root: FolderView, view_id: str) -> FolderView | None:
        stack = [root]
        while stack:
            node = stack.pop()
            if node.view_id == view_id:
                return node
            stack.extend(node.children)
        return None

    def _classify_layout(
        self,
        view_id: str,
        name: str | None,
        layout: ViewLayout | int | None,
        database_id: str | None = None,
    ) -> ResolvedView:
        """Classify a folder node by layout.

        Unknown or missing layouts resolve to ``unknown`` — never to
        ``document`` — so future server layouts cannot masquerade as
        fetchable collabs.
        """
        layout_int = self._layout_to_int(layout)
        if layout_int == 4:
            return ResolvedView(
                kind=ViewKind.CHAT,
                view_id=view_id,
                name=name,
                layout=layout_int,
            )
        if layout_int in self._DATABASE_VIEW_LAYOUTS or database_id is not None:
            return ResolvedView(
                kind=ViewKind.DATABASE_VIEW,
                view_id=view_id,
                database_id=database_id,
                name=name,
                layout=layout_int,
            )
        if layout_int in self._DOCUMENT_LAYOUTS:
            return ResolvedView(
                kind=ViewKind.DOCUMENT,
                view_id=view_id,
                name=name,
                layout=layout_int,
                has_collab=True,
                collab_type=0,
            )
        return ResolvedView(
            kind=ViewKind.UNKNOWN,
            view_id=view_id,
            database_id=database_id,
            name=name,
            layout=layout_int,
        )

    def resolve_view(
        self,
        workspace_id: str,
        view_id: str,
        databases: list[Database] | None = None,
    ) -> ResolvedView:
        """Resolve a view ID to its kind and collab availability.

        Fetches the database list at most once and shares it with folder
        enrichment; pass ``databases`` to avoid even that call.
        """
        # 1. Database join: db.id match -> database; nested view -> database_view.
        if databases is None:
            try:
                databases = self.get_databases(workspace_id)
            except Exception as e:  # noqa: BLE001 - resolve degrades to unknown
                logger.debug("resolve_view database lookup failed: %s", e)
                databases = []
        for db in databases:
            if db.id == view_id:
                return ResolvedView(
                    kind=ViewKind.DATABASE,
                    view_id=view_id,
                    database_id=db.id,
                    has_collab=True,
                    collab_type=1,
                )
            for view in db.views:
                if view.view_id == view_id:
                    return ResolvedView(
                        kind=ViewKind.DATABASE_VIEW,
                        view_id=view_id,
                        database_id=db.id,
                        name=view.name,
                        layout=self._layout_to_int(view.layout),
                    )

        # 2. Folder tree walk (enrichment reuses the databases from step 1,
        # so no second get_databases call happens here).
        try:
            root = self.get_workspace_folder(workspace_id, enrich_databases=False)
            self._enrich_folder_with_database_ids(
                workspace_id, root, databases=databases
            )
            node = self._find_view_in_folder(root, view_id)
            if node is not None:
                return self._classify_layout(
                    view_id, node.name, node.layout, node.database_id
                )
        except Exception as e:  # noqa: BLE001 - fall through to page fallback
            logger.debug("resolve_view folder lookup failed: %s", e)

        # 3. get_page fallback for nodes outside the tree. Database-view
        # layouts still classify as database_view here — only a genuinely
        # document-shaped page counts as a document.
        try:
            page = self.get_page(workspace_id, view_id)
            layout_int = self._layout_to_int(page.view.layout)
            if layout_int == 4:
                return ResolvedView(
                    kind=ViewKind.CHAT,
                    view_id=view_id,
                    name=page.view.name,
                    layout=layout_int,
                )
            if (
                layout_int in self._DATABASE_VIEW_LAYOUTS
                or page.view.database_id is not None
            ):
                return ResolvedView(
                    kind=ViewKind.DATABASE_VIEW,
                    view_id=view_id,
                    database_id=page.view.database_id,
                    name=page.view.name,
                    layout=layout_int,
                )
            return ResolvedView(
                kind=ViewKind.DOCUMENT,
                view_id=view_id,
                name=page.view.name,
                layout=layout_int,
                has_collab=True,
                collab_type=0,
            )
        except Exception as e:  # noqa: BLE001 - unknown views return 'unknown'
            logger.debug("resolve_view page fallback failed: %s", e)

        return ResolvedView(kind=ViewKind.UNKNOWN, view_id=view_id)

    # ------------------------------------------------------------------
    # Quick Note
    # ------------------------------------------------------------------

    def create_quick_note(
        self,
        workspace_id: str,
        title: str,
        content: str,
    ) -> QuickNote:
        """Create a quick note."""
        request = CreateQuickNoteParams(title=title, content=content)
        body = self._request(
            "POST",
            f"/api/workspace/{workspace_id}/quick-note",
            json_body=request.model_dump(),
        )
        response = QuickNoteResponse(**body)
        return response.data

    def list_quick_notes(
        self,
        workspace_id: str,
    ) -> QuickNotes:
        """List user quick notes."""
        body = self._request(
            "GET",
            f"/api/workspace/{workspace_id}/quick-note",
        )
        response = QuickNotesResponse(**body)
        return response.data

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def search_documents(
        self,
        workspace_id: str,
        query: str,
    ) -> list[SearchDocumentResponseItem]:
        """Semantic search in documents."""
        params = {"query": query}
        body = self._request(
            "GET",
            f"/api/search/{workspace_id}",
            params=params,
        )
        response = SearchResponse(**body)
        return response.data

    # ------------------------------------------------------------------
    # Publishing
    # ------------------------------------------------------------------

    def publish_page(
        self,
        workspace_id: str,
        view_id: str,
    ) -> None:
        """Make a page public."""
        self._request(
            "POST",
            f"/api/workspace/{workspace_id}/page-view/{view_id}/publish",
            json_body={},
        )

    def unpublish_page(
        self,
        workspace_id: str,
        view_id: str,
    ) -> None:
        """Revoke public access."""
        self._request(
            "POST",
            f"/api/workspace/{workspace_id}/page-view/{view_id}/unpublish",
            json_body={},
        )

    # ------------------------------------------------------------------
    # Import
    # ------------------------------------------------------------------

    def import_zip(
        self,
        zip_content: bytes,
    ) -> None:
        """Upload and import document data."""
        url = f"{self.base_url}/api/import"
        files = {"file": ("import.zip", zip_content, "application/zip")}
        response = self._http_client.post(
            url,
            headers=self._headers(has_body=False),
            files=files,
        )
        if response.status_code >= 400:
            self._handle_response(response)

    def create_import_task(
        self,
        import_type: str,
        data: dict[str, Any],
    ) -> CreateImportTaskResponse:
        """Create an import task (Notion, etc.)."""
        request = CreateImportTask(import_type=import_type, data=data)
        body = self._request(
            "POST",
            "/api/import/create",
            json_body=request.model_dump(),
        )
        response = ImportTaskResponse(**body)
        return response.data

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._http_client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()
