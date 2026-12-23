"""The acceptance checker must understand equivalent factual formulations."""

import importlib.util
from pathlib import Path

import pytest

from app.generation import label_revisions, valid_answer

spec = importlib.util.spec_from_file_location(
    "verify_portal", Path(__file__).resolve().parents[1] / "scripts/verify_portal.py"
)
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


def test_platform_inflection_and_acceptance_exclusion():
    answer = (
        "iOS не поддерживается на приёмке пилота, для неё отдельная тестовая сборка [1]. "
        "Firefox — да, в двух последних стабильных версиях [3]."
    )
    assert verifier.facts("K07", answer) == []


def test_document_control_checks_versions_uniqueness_and_alternatives():
    both = {"required_documents": ["B-06@1.0", "P-02@1.2"]}
    either = {"any_of_documents": ["B-06@1.0", "P-02@1.2"]}
    first = {"id": "B-06", "version": "1.0"}
    second = {"id": "P-02", "version": "1.2"}
    assert verifier.matches_documents(both, [first, second])
    assert not verifier.matches_documents(both, [first, dict(second, version="1.1")])
    assert not verifier.matches_documents(both, [first, second, first])
    assert verifier.matches_documents(either, [second])
    assert not verifier.matches_documents(either, [dict(first, version="2.0")])


def test_quota_evidence_requires_the_correct_fallback_and_cannot_pass_as_cloud():
    fallback = {"mode": "local", "reason": "cloud_quota"}
    assert verifier.matches_route("quota", fallback)
    assert not verifier.matches_route("cloud", fallback)
    for reason in ("private_context", "cloud_not_configured", "cloud_rate_limit"):
        assert not verifier.matches_route("quota", {"mode": "local", "reason": reason})
    assert not verifier.matches_route(
        "quota", {"mode": "search_only", "reason": "cloud_quota"}
    )


def test_citation_number_is_not_a_platform_version_count():
    answer = "iOS вне приёмки пилота; Firefox поддерживается в стабильных версиях [2]"
    assert "две версии" in verifier.facts("K07", answer)


def test_passing_main_fact_cannot_hide_a_contradictory_extra_claim():
    assert verifier.facts(
        "K01", "5 000. Приглашения не занимают места. Одновременное вступление не допускается [1]."
    )
    assert verifier.facts(
        "K07", "Firefox — одна из двух последних стабильных версий. iOS — отдельная тестовая сборка [1]."
    )


def test_download_delta_does_not_replace_total():
    assert "4320" in verifier.facts("K06", "Дополнительный трафик стоит 2160 ₽ [1]")


def test_positive_delta_cannot_be_followed_by_an_unchanged_total():
    calculation = "Трафик стоит 4 320 ₽, разница 2 160 ₽ [1]. "
    assert verifier.facts("K06", calculation + "Стоимость не изменяется при тех же ставках [1].")
    assert verifier.facts("K06", calculation + "Стоимость трафика не меняется [1].")
    assert not verifier.facts("K06", calculation + "Стоимость хранения не меняется [1].")


def test_sample_cannot_be_replaced_with_percentages():
    missing = verifier.facts(
        "K04",
        "Активация 71,7% выше 70%; удержание 45,3% ниже 50%; SEV-1 отсутствует [1]",
    )
    assert all(value in missing for value in ("86", "120", "39"))


@pytest.mark.parametrize(
    "case, answer",
    [
        ("K01", "15 000 подписчиков. Приглашения не занимают место [1]."),
        ("K02", "Архив. В сентябре лимит составлял 10 000 участников [1]."),
        ("K03", "Черновик. Публичные каналы не запущены. 20 000 — гипотеза нагрузки [1]."),
        ("K04", "Активация 86/120 ниже 70%, удержание 39/86 выше 50%. SEV-1 нет [1]."),
        ("K04", "Активация 86/120 > 70%, удержание 39/86 < 50%. Расширения нет [1]."),
        ("K04", "Активация 86/120 = 71,7% > 70%, удержание 39/120 = 45,3% < 50%. SEV-1 нет [1]."),
        ("K05", "Расход из резерва подписывают финансовый менеджер и руководитель продукта [1]."),
        ("K05", "Финансовый менеджер и руководитель продукта не подписывают расходы из резерва. "
                "20 000 — порог обычной статьи [1]."),
        ("K06", "Новая стоимость 2 160 ₽, прирост 4 320 ₽ [1]."),
        ("K07", "iOS вне приёмки. Firefox входит в двух стабильных версиях [1]."),
        ("K07", "Firefox не входит в две стабильные версии. iOS — отдельная тестовая сборка [1]."),
        ("K08", "Дата не указана, но ожидается 20 декабря [1]."),
    ],
    ids=["limit", "archive", "pilot", "thresholds", "severity", "sample",
         "ordinary", "signatures", "delta", "build", "browser", "date"],
)
def test_incomplete_or_contradictory_answers_fail(case, answer):
    assert verifier.facts(case, answer)


@pytest.mark.parametrize(
    "case, answer",
    [
        ("K01", "Лимит 5 000. Место непринятые приглашения не занимают [1]."),
        ("K02", "Архивная редакция. В сентябре лимит составлял 1 000 участников [1]."),
        ("K03", "Пилот 0.9 закрытый, публичные каналы за пределами пилота [1]. "
                "Черновик. 20 000 — гипотеза нагрузки для эксперимента [2]."),
        ("K04", "Активация 86/120 ≈ 71,7% ≥ 70% [1][2], удержание 39/86 ≈ 45,3% "
                "ниже 50% [1][2]. Открытого SEV-1 не было [1]."),
        ("K04", "Активация 86 из 120 (71.7%) прошла порог 70% [1][2]. "
                "Удержание 39 из 86 (45.3%) < 50%. Нет открытых SEV‑1 [1][2]."),
        ("K05", "Из резерва подписывают финансовый менеджер и руководитель продукта [1]. "
                "Порог 20000 ₽ относится к утверждённой статье [1]."),
        ("K06", "Новый объём — 720 ГБ, новая стоимость — 4 320 ₽, "
                "разница с исходной стоимостью — 2 160 ₽ [1]."),
        ("K07", "Firefox — две последние стабильные версии, "
                "iOS проходит исследовательское тестирование в отдельной сборке [1]."),
        ("K08", "У групповых видеозвонков нет даты запуска [1]."),
    ],
    ids=["limit", "archive", "pilot", "fractions", "in-words", "signatures",
         "delta", "platforms", "date"],
)
def test_equivalent_answers_pass(case, answer):
    assert verifier.facts(case, answer) == []


def test_sources_must_be_cited_with_their_exact_revisions():
    case = {"required_documents": ["B-06@1.0", "P-02@1.2"]}
    sources = [
        {"number": 1, "id": "B-06", "version": "1.0", "anchor": "s01", "url": "/docs/B-06/1.0#s01"},
        {"number": 2, "id": "P-02", "version": "1.2", "anchor": "s03", "url": "/docs/P-02/1.2#s03"},
    ]
    assert verifier.citation_errors(case, "Решение [1][2]", sources) == []
    assert verifier.citation_errors(case, "Решение [1]", sources)
    assert verifier.citation_errors(case, "Решение [1][2][3]", sources)
    sources[1]["url"] = "/docs/P-02/1.2#s01"
    assert verifier.citation_errors(case, "Решение [1][2]", sources)


def test_partial_or_empty_citations_are_not_an_answer():
    sources = [{"status": "Действует"}]
    assert valid_answer("Ответ [1]", sources)
    assert not valid_answer("Ответ [1] [1, 9]", sources)
    assert not valid_answer("[1]", sources)


def test_existing_revision_label_is_not_duplicated():
    answer = "Черновик. Идею обсуждают [1]."
    assert label_revisions(answer, [{"status": "Черновик"}]) == answer
