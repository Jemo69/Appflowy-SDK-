"""Pydantic models and enums for the AppFlowy Cloud API.

Note on ``extra="allow"``: several response models below use it deliberately.
AppFlowy Cloud adds response fields without versioning the API — strict
models broke the folder, collab, and quick-note parsers in the past
(F01/F02/F05). Unknown fields are preserved, never validated.
"""

from __future__ import annotations

import base64
import binascii
from datetime import datetime
from enum import Enum, IntEnum
from typing import Any

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class IconType(IntEnum):
    EMOJI = 0
    URL = 1
    ICON = 2


class ViewLayout(IntEnum):
    DOCUMENT = 0
    GRID = 1
    BOARD = 2
    CALENDAR = 3
    CHAT = 4
    TIMELINE = 5
    FILE = 6
    GALLERY = 7
    WHITEBOARD = 8


def parse_layout_value(value: ViewLayout | int | str | None) -> ViewLayout | int | None:
    """Coerce a raw layout value into ``ViewLayout`` when known.

    Known ordinals 0-8 map to :class:`ViewLayout`; unknown integers pass
    through as plain ``int`` so future server layouts never break parsing.
    Unparseable values (e.g. arbitrary strings) become ``None`` instead of
    raising, so one bad node cannot fail a whole folder tree.
    """
    if value is None or isinstance(value, ViewLayout):
        return value
    try:
        return ViewLayout(int(value))  # type: ignore[arg-type]
    except (ValueError, TypeError):
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
        return None


def collab_to_bytes(value: str | list[int]) -> bytes:
    """Normalize an ``encoded_collab`` wire value to raw bytes."""
    if isinstance(value, list):
        try:
            return bytes(value)
        except ValueError as e:
            raise ValueError(
                f"encoded_collab list values must be in range 0-255: {e}"
            ) from e
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        # Legacy plain-text payloads are not base64; keep them as utf-8.
        # validate=True ensures corrupt input falls back instead of
        # silently decoding to garbage.
        return value.encode("utf-8")


class ViewKind(str, Enum):
    """Classification of a view by collab availability."""

    DOCUMENT = "document"
    DATABASE_VIEW = "database_view"
    DATABASE = "database"
    CHAT = "chat"
    UNKNOWN = "unknown"


class ResolvedView(BaseModel):
    """Result of :meth:`AppFlowy.resolve_view`."""

    kind: ViewKind
    view_id: str
    database_id: str | None = None
    name: str | None = None
    layout: int | None = None
    has_collab: bool = False
    collab_type: int | None = None


class Role(str, Enum):
    """Workspace member role.

    AppFlowy Cloud's API returns the role as a string ("Owner", "Member",
    "Guest"). Older releases used integers (1, 2, 3), so ``_missing_``
    accepts both forms for backward compatibility.
    """

    OWNER = "Owner"
    MEMBER = "Member"
    GUEST = "Guest"

    @classmethod
    def _missing_(cls, value):
        if isinstance(value, int):
            return {1: cls.OWNER, 2: cls.MEMBER, 3: cls.GUEST}.get(value)
        if isinstance(value, str):
            lookup = {
                "1": cls.OWNER,
                "2": cls.MEMBER,
                "3": cls.GUEST,
                "owner": cls.OWNER,
                "member": cls.MEMBER,
                "guest": cls.GUEST,
            }
            return lookup.get(value.lower())
        return None


# ---------------------------------------------------------------------------
# Token models
# ---------------------------------------------------------------------------


class Token(BaseModel):
    """Internal token storage."""

    access_token: str = ""
    refresh_token: str = ""
    expires_in: int = 0


class TokenResponse(BaseModel):
    """Server response from authentication endpoints."""

    access_token: str
    token_type: str | None = None
    expires_in: int
    expires_at: int | None = None
    refresh_token: str
    user: dict[str, Any] | None = None
    provider_access_token: str | None = None
    provider_refresh_token: str | None = None


# ---------------------------------------------------------------------------
# Generic API response
# ---------------------------------------------------------------------------


class ApiResponse(BaseModel):
    code: int
    message: str


# ---------------------------------------------------------------------------
# Workspace & User models
# ---------------------------------------------------------------------------


class User(BaseModel):
    uuid: str
    name: str
    avatar_url: str | None = None


class Workspace(BaseModel):
    workspace_id: str
    database_storage_id: str | None = None
    owner_uid: int | None = None
    owner_name: str | None = None
    owner_email: str | None = None
    workspace_type: int | None = None
    workspace_name: str | None = None
    created_at: datetime | None = None
    icon: str | None = None
    member_count: int | None = None
    role: Role | None = None


# ---------------------------------------------------------------------------
# View / Folder models
# ---------------------------------------------------------------------------


class ViewIcon(BaseModel):
    ty: IconType | None = None
    value: str | None = None


class FolderViewMin(BaseModel):
    model_config = ConfigDict(extra="allow")

    view_id: str
    name: str
    icon: ViewIcon | None = None
    layout: ViewLayout | int | None = None
    database_id: str | None = None

    @field_validator("layout", mode="before")
    @classmethod
    def _parse_layout(cls, v):
        return parse_layout_value(v)


class FolderView(BaseModel):
    model_config = ConfigDict(extra="allow")

    view_id: str
    name: str
    icon: ViewIcon | None = None
    is_space: bool | None = None
    is_private: bool | None = None
    is_published: bool | None = None
    layout: ViewLayout | int | None = None
    database_id: str | None = None
    created_at: datetime | None = None
    last_edited_time: datetime | None = None
    is_locked: bool | None = None
    extra: dict[str, Any] | None = None
    children: list[FolderView] = Field(default_factory=list)

    @field_validator("layout", mode="before")
    @classmethod
    def _parse_layout(cls, v):
        return parse_layout_value(v)


# ---------------------------------------------------------------------------
# Database models
# ---------------------------------------------------------------------------


class Database(BaseModel):
    id: str
    views: list[FolderViewMin] = Field(default_factory=list)


class DatabaseField(BaseModel):
    id: str
    name: str | None = None
    field_type: str | None = None
    type_option: dict[str, Any] | None = None
    is_primary: bool | None = None


class DatabaseRow(BaseModel):
    id: str


class DatabaseRowUpdated(BaseModel):
    id: str
    updated_at: datetime | None = None


class DatabaseRowDetail(BaseModel):
    id: str
    cells: dict[str, Any] = Field(default_factory=dict)
    has_doc: bool | None = None
    doc: str | None = None


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class AddDatabaseRowRequest(BaseModel):
    cells: dict[str, Any] = Field(default_factory=dict)
    document: str | None = None


class UpsertDatabaseRowRequest(BaseModel):
    pre_hash: str
    cells: dict[str, Any] = Field(default_factory=dict)
    document: str | None = None


# ---------------------------------------------------------------------------
# Typed API response wrappers
# ---------------------------------------------------------------------------


class WorkspacesResponse(BaseModel):
    code: int
    message: str
    data: list[Workspace] = Field(default_factory=list)


class FolderResponse(BaseModel):
    code: int
    message: str
    data: FolderView | None = None


class DatabasesResponse(BaseModel):
    code: int
    message: str
    data: list[Database] = Field(default_factory=list)


class DatabaseFieldsResponse(BaseModel):
    code: int
    message: str
    data: list[DatabaseField] = Field(default_factory=list)


class DatabaseRowsResponse(BaseModel):
    code: int
    message: str
    data: list[DatabaseRow] = Field(default_factory=list)


class DatabaseRowsUpdatedResponse(BaseModel):
    code: int
    message: str
    data: list[DatabaseRowUpdated] = Field(default_factory=list)


class DatabaseRowDetailsResponse(BaseModel):
    code: int
    message: str
    data: list[DatabaseRowDetail] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Document (Collab) models
# ---------------------------------------------------------------------------


class CreateCollabParams(BaseModel):
    model_config = ConfigDict(extra="allow")

    encoded_collab: str | list[int]


class CollabResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    encoded_collab: str | list[int]

    @property
    def collab_bytes(self) -> bytes:
        return collab_to_bytes(self.encoded_collab)


class CollabJsonResponse(BaseModel):
    """One of the server's collab-JSON shapes.

    The server returns ``{"collab": ...}`` for documents/databases and the
    legacy ``{"payload": ...}`` shape in older deployments; ``document`` is
    accepted for completeness. Use :prop:`resolved_collab` to read whichever
    shape arrived (``None`` only when all three are absent).
    """

    model_config = ConfigDict(extra="allow")

    payload: dict[str, Any] | None = None
    collab: dict[str, Any] | None = None
    document: dict[str, Any] | None = None

    @property
    def resolved_collab(self) -> dict[str, Any] | None:
        if self.collab is not None:
            return self.collab
        if self.document is not None:
            return self.document
        return self.payload


class BatchCreateCollabParams(BaseModel):
    collabs: dict[str, str | list[int]]


class CollabDocStateParams(BaseModel):
    doc_state: str


class UpdateCollabWebParams(BaseModel):
    update: str


# ---------------------------------------------------------------------------
# Page & View models
# ---------------------------------------------------------------------------


class CreatePageParams(BaseModel):
    parent_view_id: str
    layout: ViewLayout | int = ViewLayout.DOCUMENT
    name: str | None = None
    page_data: dict[str, Any] | None = None

    @field_validator("layout", mode="before")
    @classmethod
    def _validate_layout(cls, v):
        # Fail fast client-side: the server only knows layouts 0-8.
        # (Response parsing stays tolerant via parse_layout_value.)
        layout = parse_layout_value(v)
        if layout is None or int(layout) not in range(9):
            raise ValueError(f"Unknown view layout: {v!r} (expected 0-8)")
        return layout


class PageCollabData(BaseModel):
    model_config = ConfigDict(extra="allow")

    encoded_collab: str | list[int]
    row_data: dict[str, Any] | None = None

    @property
    def collab_bytes(self) -> bytes:
        return collab_to_bytes(self.encoded_collab)


class PageCollab(BaseModel):
    view: FolderView
    data: PageCollabData
    owner: User


class AppendBlockToPageParams(BaseModel):
    blocks: list[dict[str, Any]]


class CreateOrphanedViewParams(BaseModel):
    layout: ViewLayout | int = ViewLayout.DOCUMENT
    name: str | None = None

    @field_validator("layout", mode="before")
    @classmethod
    def _validate_layout(cls, v):
        layout = parse_layout_value(v)
        if layout is None or int(layout) not in range(9):
            raise ValueError(f"Unknown view layout: {v!r} (expected 0-8)")
        return layout


class DuplicatePageParams(BaseModel):
    parent_view_id: str | None = None


# ---------------------------------------------------------------------------
# Quick Note models
# ---------------------------------------------------------------------------


class CreateQuickNoteParams(BaseModel):
    title: str
    content: str


class QuickNote(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    title: str
    content: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class QuickNotes(BaseModel):
    """Quick-note list.

    The server sends ``quick_notes``; ``items`` is the legacy SDK key. A
    single ``items`` field stores the notes — ``quick_notes`` is accepted
    as a validation alias (server spelling wins when both arrive) and
    exposed as a read property, so the two spellings can never diverge.
    """

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    items: list[QuickNote] = Field(
        default_factory=list,
        validation_alias=AliasChoices("quick_notes", "items"),
    )
    has_more: bool = False

    @property
    def quick_notes(self) -> list[QuickNote]:
        return self.items


# ---------------------------------------------------------------------------
# Search models
# ---------------------------------------------------------------------------


class SearchDocumentRequest(BaseModel):
    query: str


class SearchDocumentResponseItem(BaseModel):
    view_id: str
    name: str
    snippet: str | None = None


# ---------------------------------------------------------------------------
# Publishing models
# ---------------------------------------------------------------------------


class PublishPageParams(BaseModel):
    pass


# ---------------------------------------------------------------------------
# Import models
# ---------------------------------------------------------------------------


class CreateImportTask(BaseModel):
    import_type: str
    data: dict[str, Any]


class CreateImportTaskResponse(BaseModel):
    task_id: str


# ---------------------------------------------------------------------------
# Typed API response wrappers (New)
# ---------------------------------------------------------------------------


class CollabResponseWrapper(BaseModel):
    code: int
    message: str
    data: CollabResponse


class CollabJsonResponseWrapper(BaseModel):
    code: int
    message: str
    data: CollabJsonResponse


class PageResponse(BaseModel):
    code: int
    message: str
    data: FolderView


class PageCollabResponse(BaseModel):
    code: int
    message: str
    data: PageCollab


class QuickNoteResponse(BaseModel):
    code: int
    message: str
    data: QuickNote


class QuickNotesResponse(BaseModel):
    code: int
    message: str
    data: QuickNotes


class SearchResponse(BaseModel):
    code: int
    message: str
    data: list[SearchDocumentResponseItem]


class ImportTaskResponse(BaseModel):
    code: int
    message: str
    data: CreateImportTaskResponse
