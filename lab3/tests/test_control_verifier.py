"""The acceptance checker must understand equivalent factual formulations."""

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "verify_portal", Path(__file__).resolve().parents[1] / "scripts/verify_portal.py"
)
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


def test_platform_inflection_and_acceptance_exclusion():
    answer = "iOS не поддерживается на приёмке пилота, Firefox — да, в двух последних стабильных версиях. [1][3]"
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
    assert r"дв(?:е|а|ух)|2" in verifier.facts("K07", answer)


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
