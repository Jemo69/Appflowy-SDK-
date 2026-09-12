"""Regression tests for the 0.2.0 SDK repair (F01-F06 + pre-ship review)."""

import base64

import pytest
import respx
from httpx import Response
from pydantic import ValidationError as PydanticValidationError

from appflowysdk import AppFlowy, normalize_collab_type
from appflowysdk.exceptions import APIError
from appflowysdk.models import (
    CollabJsonResponse,
    CollabResponse,
    FolderView,
    PageCollabData,
    QuickNotesResponse,
    ResolvedView,
    ViewKind,
    ViewLayout,
    collab_to_bytes,
    parse_layout_value,
)

BASE = "https://beta.appflowy.cloud"
WS = "ws1"


def make_client() -> AppFlowy:
    return AppFlowy(email="test@example.com", password="password")


# ---------------------------------------------------------------------------
# Layout validator (B3)
# ---------------------------------------------------------------------------


def test_parse_layout_known_values():
    assert parse_layout_value(0) == ViewLayout.DOCUMENT
    assert parse_layout_value(7) == ViewLayout.GALLERY
    assert parse_layout_value(8) == ViewLayout.WHITEBOARD
    assert parse_layout_value("7") == ViewLayout.GALLERY
    assert parse_layout_value(None) is None


def test_parse_layout_future_int_passes_through():
    assert parse_layout_value(99) == 99


def test_parse_layout_garbage_returns_none_not_crash():
    assert parse_layout_value("document") is None
    folder_view = FolderView(view_id="v", name="n", layout="document")
    assert folder_view.layout is None


# ---------------------------------------------------------------------------
# collab_to_bytes (B5)
# ---------------------------------------------------------------------------


def test_collab_bytes_from_list():
    assert collab_to_bytes([1, 2, 3]) == b"\x01\x02\x03"
    assert CollabResponse(encoded_collab=[2, 36]).collab_bytes == bytes([2, 36])
    assert PageCollabData(encoded_collab=[2, 36]).collab_bytes == bytes([2, 36])


def test_collab_bytes_from_base64_string():
    raw = b"hello-collab"
    encoded = base64.b64encode(raw).decode()
    assert collab_to_bytes(encoded) == raw


def test_collab_bytes_out_of_range_raises():
    with pytest.raises(ValueError):
        collab_to_bytes([999])


def test_collab_bytes_invalid_base64_falls_back_to_utf8():
    # "!!!" is not valid base64 (bad padding) -> legacy utf-8 fallback.
    assert collab_to_bytes("!!!") == b"!!!"


# ---------------------------------------------------------------------------
# resolved_collab precedence (B4)
# ---------------------------------------------------------------------------


def test_resolved_collab_prefers_collab_even_when_empty():
    r = CollabJsonResponse(collab={}, payload={"a": 1})
    assert r.resolved_collab == {}


def test_resolved_collab_document_and_payload_shapes():
    assert CollabJsonResponse(document={"d": 1}).resolved_collab == {"d": 1}
    assert CollabJsonResponse(payload={"p": 1}).resolved_collab == {"p": 1}
    assert CollabJsonResponse().resolved_collab is None


# ---------------------------------------------------------------------------
# QuickNotes dual-key (B6, F05)
# ---------------------------------------------------------------------------


def test_quick_notes_server_shape():
    q = QuickNotesResponse(
        code=0, message="ok", data={"quick_notes": [], "has_more": False}
    )
    assert q.data.items == [] and q.data.quick_notes == []


def test_quick_notes_legacy_shape():
    q = QuickNotesResponse(
        code=0,
        message="ok",
        data={"items": [{"id": "a", "title": "t", "content": "c"}]},
    )
    assert len(q.data.quick_notes) == 1
    assert q.data.quick_notes[0].id == "a"


def test_quick_notes_both_keys_stay_in_sync():
    q = QuickNotesResponse(
        code=0,
        message="ok",
        data={
            "items": [{"id": "1", "title": "t", "content": "c"}],
            "quick_notes": [{"id": "2", "title": "t", "content": "c"}],
        },
    )
    # quick_notes wins, and both accessors agree afterwards.
    assert [n.id for n in q.data.items] == ["2"]
    assert [n.id for n in q.data.quick_notes] == ["2"]


def test_quick_notes_empty_items_does_not_drop_quick_notes():
    # Audit probe: empty legacy key alongside populated server key.
    q = QuickNotesResponse(
        code=0,
        message="ok",
        data={
            "quick_notes": [{"id": "1", "title": "note", "content": "body"}],
            "items": [],
        },
    )
    assert len(q.data.items) == 1
    assert len(q.data.quick_notes) == 1


# ---------------------------------------------------------------------------
# collab_type normalization (B8)
# ---------------------------------------------------------------------------


def test_normalize_collab_type():
    assert normalize_collab_type(None) is None
    assert normalize_collab_type(1) == 1
    assert normalize_collab_type("1") == 1
    assert normalize_collab_type("Document") == 0
    assert normalize_collab_type("database") == 1
    assert normalize_collab_type("database-row") == 4
    assert normalize_collab_type("DatabaseRow") == 4
    assert normalize_collab_type("workspace_database") == 2
    with pytest.raises(ValueError):
        normalize_collab_type("nope")


@respx.mock
def test_get_collab_forwards_collab_type_name():
    client = make_client()
    route = respx.get(f"{BASE}/api/workspace/{WS}/collab/o1").mock(
        return_value=Response(
            200, json={"code": 0, "message": "ok", "data": {"encoded_collab": "e"}}
        )
    )
    client.get_collab(WS, "o1", collab_type="Database")
    assert route.calls[0].request.url.params["collab_type"] == "1"


@respx.mock
def test_get_collab_json_retries_on_1008_mismatch():
    client = make_client()
    route = respx.get(f"{BASE}/api/workspace/v1/{WS}/collab/o1/json").mock(
        side_effect=[
            Response(
                400,
                json={
                    "code": 1008,
                    "message": "stored=Database, requested=Document",
                },
            ),
            Response(
                200,
                json={
                    "code": 0,
                    "message": "ok",
                    "data": {"collab": {"document": {"blocks": {}}}},
                },
            ),
        ]
    )
    out = client.get_collab_json(WS, "o1", collab_type=0)
    assert route.call_count == 2
    assert route.calls[1].request.url.params["collab_type"] == "1"
    assert out.resolved_collab == {"document": {"blocks": {}}}


@respx.mock
def test_get_collab_json_no_retry_without_1008():
    client = make_client()
    route = respx.get(f"{BASE}/api/workspace/v1/{WS}/collab/o1/json").mock(
        return_value=Response(400, json={"code": 3, "message": "boom"})
    )
    with pytest.raises(APIError):
        client.get_collab_json(WS, "o1")
    assert route.call_count == 1


@respx.mock
def test_get_collab_json_no_retry_when_types_match():
    client = make_client()
    route = respx.get(f"{BASE}/api/workspace/v1/{WS}/collab/o1/json").mock(
        return_value=Response(
            400,
            json={"code": 1008, "message": "stored=Database, requested=Database"},
        )
    )
    with pytest.raises(APIError):
        client.get_collab_json(WS, "o1", collab_type=1)
    assert route.call_count == 1


# ---------------------------------------------------------------------------
# Headers (F04) + publish consistency (M5)
# ---------------------------------------------------------------------------


@respx.mock
def test_get_omits_content_type_post_sends_it():
    client = make_client()
    get_route = respx.get(f"{BASE}/api/workspace/{WS}/database").mock(
        return_value=Response(200, json={"code": 0, "message": "ok", "data": []})
    )
    client.get_databases(WS)
    assert "content-type" not in get_route.calls[0].request.headers

    post_route = respx.post(f"{BASE}/api/workspace/{WS}/quick-note").mock(
        return_value=Response(
            200,
            json={
                "code": 0,
                "message": "ok",
                "data": {"id": "a", "title": "t", "content": "c"},
            },
        )
    )
    client.create_quick_note(WS, "t", "c")
    assert post_route.calls[0].request.headers.get("content-type") == "application/json"


@respx.mock
def test_publish_unpublish_both_send_json_body():
    client = make_client()
    pub = respx.post(f"{BASE}/api/workspace/{WS}/page-view/v1/publish").mock(
        return_value=Response(200, json={"code": 0, "message": "ok"})
    )
    unpub = respx.post(f"{BASE}/api/workspace/{WS}/page-view/v1/unpublish").mock(
        return_value=Response(200, json={"code": 0, "message": "ok"})
    )
    client.publish_page(WS, "v1")
    client.unpublish_page(WS, "v1")
    assert pub.calls[0].request.headers.get("content-type") == "application/json"
    assert unpub.calls[0].request.headers.get("content-type") == "application/json"


# ---------------------------------------------------------------------------
# Folder enrichment flag (B2)
# ---------------------------------------------------------------------------


@respx.mock
def test_get_workspace_folder_enrichment_opt_out():
    client = make_client()
    respx.get(f"{BASE}/api/workspace/{WS}/folder").mock(
        return_value=Response(
            200,
            json={
                "code": 0,
                "message": "ok",
                "data": {"view_id": "root", "name": "r", "layout": 0},
            },
        )
    )
    db_route = respx.get(f"{BASE}/api/workspace/{WS}/database").mock(
        return_value=Response(200, json={"code": 0, "message": "ok", "data": []})
    )
    client.get_workspace_folder(WS, enrich_databases=False)
    assert db_route.call_count == 0


@respx.mock
def test_get_workspace_folder_enrichment_stamps_database_id():
    client = make_client()
    respx.get(f"{BASE}/api/workspace/{WS}/folder").mock(
        return_value=Response(
            200,
            json={
                "code": 0,
                "message": "ok",
                "data": {
                    "view_id": "root",
                    "name": "r",
                    "layout": 0,
                    "children": [{"view_id": "v1", "name": "gal", "layout": 7}],
                },
            },
        )
    )
    respx.get(f"{BASE}/api/workspace/{WS}/database").mock(
        return_value=Response(
            200,
            json={
                "code": 0,
                "message": "ok",
                "data": [{"id": "db1", "views": [{"view_id": "v1", "name": "gal"}]}],
            },
        )
    )
    folder = client.get_workspace_folder(WS)
    assert folder.children[0].database_id == "db1"


# ---------------------------------------------------------------------------
# resolve_view (F06, B2, B3, M1)
# ---------------------------------------------------------------------------

DB_DOC = {"id": "db1", "views": [{"view_id": "v-gal", "name": "gal", "layout": 7}]}


@respx.mock
def test_resolve_view_database_single_fetch():
    client = make_client()
    respx.get(f"{BASE}/api/workspace/{WS}/database").mock(
        return_value=Response(200, json={"code": 0, "message": "ok", "data": [DB_DOC]})
    )
    result = client.resolve_view(WS, "db1")
    assert result.kind == "database"
    assert result.collab_type == 1
    assert result.has_collab is True
    # Database hit short-circuits: folder and page are never fetched.
    assert respx.calls.call_count == 1


@respx.mock
def test_resolve_view_database_view():
    client = make_client()
    respx.get(f"{BASE}/api/workspace/{WS}/database").mock(
        return_value=Response(200, json={"code": 0, "message": "ok", "data": [DB_DOC]})
    )
    result = client.resolve_view(WS, "v-gal")
    assert result.kind == "database_view"
    assert result.database_id == "db1"
    assert result.has_collab is False
    assert respx.calls.call_count == 1


@respx.mock
def test_resolve_view_document_chat_unknown_via_folder():
    client = make_client()
    respx.get(f"{BASE}/api/workspace/{WS}/database").mock(
        return_value=Response(200, json={"code": 0, "message": "ok", "data": []})
    )
    respx.get(f"{BASE}/api/workspace/{WS}/folder").mock(
        return_value=Response(
            200,
            json={
                "code": 0,
                "message": "ok",
                "data": {
                    "view_id": "root",
                    "name": "r",
                    "layout": 0,
                    "children": [
                        {"view_id": "doc1", "name": "d", "layout": 0},
                        {"view_id": "wb1", "name": "w", "layout": 8},
                        {"view_id": "chat1", "name": "c", "layout": 4},
                        {"view_id": "fut1", "name": "f", "layout": 99},
                    ],
                },
            },
        )
    )
    doc = client.resolve_view(WS, "doc1")
    assert (doc.kind, doc.collab_type, doc.has_collab) == (
        "document",
        0,
        True,
    )
    wb = client.resolve_view(WS, "wb1")
    assert wb.kind == "document"  # WHITEBOARD is standalone, not a db view
    chat = client.resolve_view(WS, "chat1")
    assert chat.kind == "chat" and chat.has_collab is False
    fut = client.resolve_view(WS, "fut1")
    assert fut.kind == "unknown"  # future layouts never fake "document"


@respx.mock
def test_resolve_view_unknown_when_nothing_matches():
    client = make_client()
    respx.get(f"{BASE}/api/workspace/{WS}/database").mock(
        return_value=Response(200, json={"code": 0, "message": "ok", "data": []})
    )
    respx.get(f"{BASE}/api/workspace/{WS}/folder").mock(
        return_value=Response(
            200,
            json={
                "code": 0,
                "message": "ok",
                "data": {"view_id": "root", "name": "r", "layout": 0},
            },
        )
    )
    respx.get(f"{BASE}/api/workspace/{WS}/page-view/missing").mock(
        return_value=Response(404, json={"code": 404, "message": "not found"})
    )
    result = client.resolve_view(WS, "missing")
    assert result.kind == "unknown"
    assert result.has_collab is False


@respx.mock
def test_resolve_view_accepts_prefetched_databases():
    client = make_client()
    respx.get(f"{BASE}/api/workspace/{WS}/database").mock(
        return_value=Response(200, json={"code": 0, "message": "ok", "data": [DB_DOC]})
    )
    databases = client.get_databases(WS)
    before = respx.calls.call_count
    result = client.resolve_view(WS, "v-gal", databases=databases)
    assert result.kind == "database_view"
    assert respx.calls.call_count == before  # zero extra HTTP calls


# ---------------------------------------------------------------------------
# Request-side layout validation (M4)
# ---------------------------------------------------------------------------


def test_create_page_rejects_unknown_layout():
    client = make_client()
    with pytest.raises(PydanticValidationError):
        client.create_page(WS, "parent", layout=99)


def test_create_orphaned_view_rejects_unknown_layout():
    client = make_client()
    with pytest.raises(PydanticValidationError):
        client.create_orphaned_view(WS, layout=99)


def test_resolved_view_is_typed_model():
    assert isinstance(
        ResolvedView(
            kind="document",
            view_id="v",
            name="n",
            layout=0,
            has_collab=True,
            collab_type=0,
        ),
        ResolvedView,
    )
    assert ResolvedView(kind="chat", view_id="v").kind == ViewKind.CHAT


@respx.mock
def test_resolve_view_page_fallback_classifies_database_view():
    # Audit BLOCKER 02: a DB-layout view found only via get_page must not
    # come back as a document with has_collab=True.
    client = make_client()
    respx.get(f"{BASE}/api/workspace/{WS}/database").mock(
        return_value=Response(200, json={"code": 0, "message": "ok", "data": []})
    )
    respx.get(f"{BASE}/api/workspace/{WS}/folder").mock(
        return_value=Response(
            200,
            json={
                "code": 0,
                "message": "ok",
                "data": {"view_id": "root", "name": "r", "layout": 0},
            },
        )
    )
    respx.get(f"{BASE}/api/workspace/{WS}/page-view/ext1").mock(
        return_value=Response(
            200,
            json={
                "code": 0,
                "message": "ok",
                "data": {
                    "view": {"view_id": "ext1", "name": "grid", "layout": 1},
                    "data": {"encoded_collab": "e"},
                    "owner": {"uuid": "u1", "name": "User 1"},
                },
            },
        )
    )
    result = client.resolve_view(WS, "ext1")
    assert result.kind == ViewKind.DATABASE_VIEW
    assert result.has_collab is False
    assert result.collab_type is None
