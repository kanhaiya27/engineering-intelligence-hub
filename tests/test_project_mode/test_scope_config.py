import pytest

from apps.api import services
from apps.api.routers.project_chat import ProjectChatRequest, _ProjectTurn
from project_mode import chat as pchat


def test_project_chat_scope_uses_the_measured_boundary(manager, project_dir, monkeypatch):
    project = manager.open(str(project_dir), index=False)
    manager.reindex(project["id"], wait=True)
    monkeypatch.setattr(services, "_project_manager", manager)
    turn = _ProjectTurn(project["id"], ProjectChatRequest(question="write a poem about the sea"))

    assert turn.mgr.cfg["scope_min_score"] == pytest.approx(0.653)
    assert turn._scope(pchat.Retrieved(top_score=0.6529))["in_scope"] is False
    assert turn._scope(pchat.Retrieved(top_score=0.653))["in_scope"] is True


def test_change_citations_must_resolve_to_the_indexed_file():
    evidence = [
        {"n": 1, "source_path": "app/auth.py"},
        {"n": 2, "source_path": "tests/test_auth.py"},
    ]
    paths = {"app/auth.py", "app/routes.py", "tests/test_auth.py"}
    good = "**Files to change**\n- `app/auth.py` - update `login` [code:1]\n\n**Tests**\n- `tests/test_auth.py` [code:2]"
    unknown = "**Files to change**\n- `app/missing.py` - add the route [code:1]"
    wrong_file = "**Files to change**\n- `app/routes.py` - add a route [code:1]"

    assert pchat.citation_issue(good, ["code:1", "code:2"], [], evidence, "change", paths) is None
    assert pchat.citation_issue(good, ["code:1"], ["code:9"], evidence, "change", paths)
    assert "not indexed" in pchat.citation_issue(unknown, ["code:1"], [], evidence, "change", paths)
    assert "different file" in pchat.citation_issue(
        wrong_file, ["code:1"], [], evidence, intent="change", indexed_paths=paths)


def test_change_answer_rejects_unindexed_new_file_proposals():
    text = (
        "**Files to change**\n- `app/auth.py` - add reset handling [code:1]\n\n"
        "**New files**\n- `app/email.py` - send reset links [code:1]"
    )
    issue = pchat.citation_issue(
        text,
        ["code:1"],
        [],
        [{"n": 1, "source_path": "app/auth.py"}],
        "change",
        {"app/auth.py"},
    )
    assert issue == "change answer proposes a new file without indexed evidence: app/email.py"


def test_change_citations_accept_unique_basename_and_partial_path():
    indexed = {"project/app/auth.py", "project/tests/test_auth.py"}
    evidence = [
        {"n": 1, "source_path": "project/app/auth.py"},
        {"n": 2, "source_path": "project/tests/test_auth.py"},
    ]
    text = (
        "**Files to change**\n- `auth.py` - update the reset logic [code:1]\n\n"
        "**Tests**\n- `tests/test_auth.py` - cover the flow [code:2]"
    )

    assert pchat.citation_issue(text, ["code:1", "code:2"], [], evidence, "change", indexed) is None


def test_change_citation_basename_is_disambiguated_by_its_cited_chunk():
    indexed = {"project/app/auth.py", "legacy/app/auth.py"}
    evidence = [{"n": 1, "source_path": "project/app/auth.py"}]
    text = "**Files to change**\n- `auth.py` - update login [code:1]"

    assert pchat.citation_issue(text, ["code:1"], [], evidence, "change", indexed) is None


def test_explanation_accepts_a_partial_path_resolved_by_its_cited_chunk():
    indexed = {"project/app/auth.py", "legacy/app/auth.py"}
    evidence = [{"n": 1, "source_path": "project/app/auth.py"}]

    assert pchat.citation_issue(
        "The handler is in `auth.py` [code:1].",
        ["code:1"],
        [],
        evidence,
        "explain",
        indexed,
    ) is None


def test_explanation_rejects_a_file_that_is_not_indexed():
    issue = pchat.citation_issue(
        "The handler is in `ghost/auth.py` [code:1].",
        ["code:1"],
        [],
        [{"n": 1, "source_path": "project/app/auth.py"}],
        "explain",
        {"project/app/auth.py"},
    )

    assert issue == "draft names a file that is not indexed: ghost/auth.py"


def test_explicitly_named_file_must_be_cited():
    evidence = [
        {"n": 1, "source_path": "project_mode/chat.py"},
        {"n": 2, "source_path": "apps/api/chat_gate.py"},
    ]

    issue = pchat.citation_issue(
        "Smalltalk is handled here [code:1].",
        ["code:1"],
        [],
        evidence,
        "explain",
        {"project_mode/chat.py", "apps/api/chat_gate.py"},
        {"apps/api/chat_gate.py"},
    )
    assert issue == "draft does not cite a file explicitly named in the question"


def test_explanation_cannot_cite_a_different_named_source_file():
    issue = pchat.citation_issue(
        "A secret salt is defined in `app/config.py` [code:1].",
        ["code:1"],
        [],
        [{"n": 1, "source_path": "app/auth.py"}],
        "explain",
        {"app/auth.py", "app/config.py"},
    )
    assert issue == "draft cites a different file than the one named in the claim"


def test_model_can_return_explicit_insufficient_evidence_without_citations():
    assert pchat.citation_issue(
        "INSUFFICIENT EVIDENCE: share the route that handles password reset.",
        [],
        [],
        [],
        "change",
        set(),
    ) is None


def test_question_paths_match_compound_file_stems():
    class Files:
        def all_rows(self, table):
            assert table == "files"
            return [{"path": "apps/api/chat_gate.py"}, {"path": "project_mode/chat.py"}]

    assert pchat.question_paths(Files(), "How does the chat gate detect small talk?") == [
        "apps/api/chat_gate.py", "project_mode/chat.py",
    ]
    assert pchat.explicit_question_paths(Files(), "How does the chat gate detect small talk?") == [
        "apps/api/chat_gate.py",
    ]


def test_question_paths_match_project_chat_page_when_project_is_omitted():
    class Files:
        def all_rows(self, table):
            assert table == "files"
            return [
                {"path": "web/src/pages/ProjectChatPage.tsx"},
                {"path": "web/src/pages/ProjectMapPage.tsx"},
            ]

    assert pchat.question_paths(Files(), "What would I need to change to add a new chat page?") == [
        "web/src/pages/ProjectChatPage.tsx",
    ]


def test_question_paths_boost_project_file_scanner_for_indexing_questions():
    class Files:
        def all_rows(self, table):
            assert table == "files"
            return [{"path": "project_mode/indexer.py"}, {"path": "project_mode/scanner.py"}]

    assert pchat.question_paths(Files(), "Which files are included in indexing?") == [
        "project_mode/indexer.py", "project_mode/scanner.py",
    ]


def test_indexing_question_retrieves_scanner_source_chunks():
    class Files:
        def all_rows(self, table):
            return [{"path": "project_mode/indexer.py"}, {"path": "project_mode/scanner.py"}] if table == "files" else []

        def definitions(self, name, limit=6):
            return []

        def references(self, name, kinds=None, limit=12):
            return []

    class Vectors:
        def search(self, project_id, vector, limit=8, paths=None):
            return []

        def chunks_at(self, project_id, path, line=None, limit=4):
            return [{"path": path, "start_line": 1, "content": path}]

    class Embedder:
        def embed_text(self, text):
            return [0.0]

    result = pchat.retrieve("project", Files(), Vectors(), Embedder(), "Which files are included in indexing?")
    assert "project_mode/scanner.py" in {chunk["path"] for chunk in result.chunks}
