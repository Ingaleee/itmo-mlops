import copy
import json

import pytest

from app.corpus import inspect
from app.generation import context
from app.knowledge import Knowledge, build
from app.token_budget import Budget


def write(tmp_path, corpus):
    source = tmp_path / "corpus.json"
    source.write_text(json.dumps(corpus, ensure_ascii=False), encoding="utf-8")
    target = tmp_path / "knowledge.db"
    build(source, target)
    return source, Knowledge(target)


def test_filters_exact_versions_and_unique_cards(tmp_path, corpus):
    source, k = write(tmp_path, corpus)
    current = k.search("M-05")
    assert [(c["id"], c["version"]) for c in current["cards"]] == [("M-05", "2.0")]
    archive = k.search("M-05", statuses=["Архив"])
    assert archive["cards"][0]["version"] == "1.1"
    assert k.get("M-05", "1.1")["status"] == "Архив"
    with pytest.raises(ValueError):
        k.get("M-05", "9.9")
    result = k.search("лимиты каналов", path=["Section 0", "Subsection 0"])
    assert len(result["cards"]) == 3
    assert all(c["path"] == ["Section 0", "Subsection 0"] for c in result["cards"])
    assert len({(c["id"], c["version"]) for c in result["cards"]}) == 3


def test_failed_build_preserves_published_snapshot(tmp_path, corpus):
    source, k = write(tmp_path, corpus)
    before = k.metadata()
    corpus["sections"][0]["subsections"][0]["documents"][0]["visibility"] = "unknown"
    source.write_text(json.dumps(corpus), encoding="utf-8")
    with pytest.raises(ValueError):
        build(source, k.path)
    assert k.metadata() == before and k.get("M-05", "2.0")["version"] == "2.0"


@pytest.mark.parametrize("first,second", [("1.1", "2.0"), ("2.0", "1.1")])
def test_comparison_respects_all_explicit_revisions(tmp_path, corpus, first, second):
    _, store = write(tmp_path, corpus)
    query = f"Сравни M-05@{first} и m-05@{second}"
    both = store.search(query, statuses=["Действует", "Архив"])
    assert {(c["version"], c["status"]) for c in both["cards"]} == {
        ("2.0", "Действует"), ("1.1", "Архив")
    }
    assert {s["version"] for s in context(both, query, Budget())} == {"1.1", "2.0"}
    assert [c["version"] for c in store.search(query)["cards"]] == ["2.0"]
    assert not store.search(query, path=["Section 0"])["cards"]
    assert not store.search("M-05@9.9", statuses=["Действует", "Архив"])["cards"]


def test_exact_references_do_not_cross_join_ids_and_versions(tmp_path, corpus):
    _, store = write(tmp_path, corpus)
    cards = store.search(
        "M-05@2.0, A-02@1.0, M-05@2.0", statuses=["Действует", "Архив"]
    )["cards"]
    assert sorted((c["id"], c["version"]) for c in cards) == [
        ("A-02", "1.0"), ("M-05", "2.0")
    ]
    sources = context({"cards": cards}, "Сравни M-05@2.0 и A-02@1.0", Budget())
    assert {s["id"] for s in sources} == {"M-05", "A-02"}


def test_current_product_version_precedes_draft_and_revision_notes(tmp_path, corpus):
    _, store = write(tmp_path, corpus)
    cards = store.search("A-02 A-03")["cards"]
    draft, current = cards
    draft["status"] = "Черновик"
    draft["links"] = [current["id"] + "@" + current["version"]]
    revision = current["fragments"][0]
    revision["text"] = "Редакция документа 3.2 изменила заголовок."
    current["fragments"].append(dict(revision, anchor="s03", text="В пилоте 1.7 режим закрытый."))
    sources = context({"cards": cards}, "Какой режим доступа?", Budget())
    assert sources[0]["text"].startswith("В пилоте 1.7")
    assert sources[1]["status"] == "Черновик"


@pytest.mark.parametrize(
    "mutation",
    [
        "visibility",
        "date",
        "duplicate_anchor",
        "duplicate_revision",
        "path",
        "reference",
    ],
)
def test_strict_source_rejects_invalid_input(corpus, mutation):
    doc = corpus["sections"][0]["subsections"][0]["documents"][0]
    if mutation == "visibility":
        doc.pop("visibility")
    elif mutation == "date":
        doc["date"] = "2026-02-30"
    elif mutation == "duplicate_anchor":
        doc["sections"][1]["anchor"] = "s01"
    elif mutation == "duplicate_revision":
        corpus["sections"][0]["subsections"][0]["documents"][1] = copy.deepcopy(doc)
    elif mutation == "path":
        doc["path"] = ["Wrong", "Path"]
    elif mutation == "reference":
        doc["links"] = ["Z-99@1.0"]
    with pytest.raises(ValueError):
        inspect(json.dumps(corpus).encode())


def test_escaped_duplicate_json_member_rejected(corpus):
    text = json.dumps(corpus).replace(
        '"schema_version": 1', '"schema_version": 1,"schema_versio\\u006e":1', 1
    )
    with pytest.raises(ValueError, match="duplicate JSON member"):
        inspect(text.encode())
