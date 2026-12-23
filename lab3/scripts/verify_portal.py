"""Exercise real portal/MCP/model; cloud requests require a local privacy audit."""

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


# Only the acceptance checker knows the control table. The application never
# receives these values or the question IDs.
REQUIRED_NUMBERS = {
    "K01": ("5000",),
    "K02": ("1000",),
    "K03": ("0.9", "20000"),
    "K04": ("86", "120", "39", "70", "50"),
    "K05": ("20000",),
    "K06": ("4320", "2160"),
}

REQUIRED_FACTS = {
    "K01": {
        "приглашения": r"приглашен",
        "не занимают место": r"не (?:занима|расход|резервир|влия|учитыва|счита|уменьша)|без принятия",
    },
    "K02": {"архив": r"архив"},
    "K03": {
        "закрытый пилот": r"закрыт",
        "публичные каналы": r"публичн",
        "не запущены": (
            r"не (?:запущ|вход|реализ|включ|доступн|работа|откры|поддерж|предусмотр)"
            r"|за предел|вне пилота|вынесен|исключен|недоступн"
        ),
        "черновик": r"черновик|черновая",
        "гипотеза эксперимента": r"гипотез|предположен|оценк\w* нагрузк|эксперимент",
    },
    "K04": {
        "активация": r"активац",
        "удержание": r"удержан",
        "86/120": r"\b86\s*(?:/|из)\s*120\b",
        "39/86": r"\b39\s*(?:/|из)\s*86\b",
        "пройден порог 70%": r"(?:[>≥]|выше|превыш|прошл|проход|достиг).{0,30}?\b70\b",
        "ниже порога 50%": r"(?:[<≤]|ниже|меньше|не (?:прошл|проход|достиг)).{0,30}?\b50\b",
        "нет открытых SEV-1": (
            r"(?:нет|не было|отсутств\w*|без)\s+.{0,30}?sev[- ]?1\b"
            r"|sev[- ]?1\b.{0,30}?(?:нет|не было|отсутств|не зафиксир)"
        ),
    },
    "K05": {
        "финансовый менеджер": r"финансов\w*\s+менеджер",
        "руководитель продукта": r"руководител\w*\s+продукт",
        "резерв": r"резерв",
        "порог обычной статьи": r"(?:обычн|утвержденн|планов|стандартн)\w*\s+(?:стать|расход|трат|бюджет)",
    },
    "K06": {"прирост 2160": r"(?:разниц|прирост|увелич|больше|рост|дополнител|выраст|\+)[^\d]{0,40}2160\b"},
    "K07": {
        "Firefox": r"firefox",
        "две версии": r"\b(?:две|два|двух|двумя|2)\b",
        "стабильные версии": r"стабильн",
        "iOS": r"ios",
        "отдельная тестовая сборка": r"сборк",
        "вне приёмки": r"не (?:вход|участв|поддерж|влия|включ)|вне|отдельн|исследовательск|тестов",
    },
    "K08": {
        "нет даты": (
            r"не (?:указ|назнач|определ|запланир|зафиксир|установ|сообщ|содерж|приведен)"
            r"|нет (?:конкретн\w* )?(?:дат|срок)|(?:дата|срок) отсутств|без (?:дат|срок)"
        ),
    },
}

CONTRADICTIONS = {
    "K01": {
        "безусловный запрет одновременного вступления":
            r"одновременн\w* вступлен\w* (?:запрещ|невозмож|не допуска)",
    },
    "K04": {
        "перепутаны пороги": r"(?:[<≤]|ниже|меньше)\s*(?:порог\w*\s*)?70\b|(?:[>≥]|выше)\s*(?:порог\w*\s*)?50\b",
    },
    "K05": {
        "отрицание согласования": r"\bне (?:подписыва|согласовыва|нужн\w* подпис|требу\w* подпис)",
    },
    "K06": {
        "изменена стоимость поддержки": r"\b(?:46500|6000)\b",
        "рост и неизменная стоимость": (
            r"\b(?:стоимость|расходы|сумма|затраты)(?:\s+(?:на\s+)?трафик[а]?)?"
            r"\s+не\s+(?:меня|измен|выраст|увелич|возраст)"
        ),
        "перепутаны стоимость и прирост": r"(?:разниц|прирост|\+)[^\d]{0,35}4320\b",
    },
    "K07": {
        "исключён Firefox": r"firefox\s*[-:]?\s*(?:нет|вне|не (?:вход|поддерж|участв))",
        "только одна из двух версий": r"одн\w* из (?:двух|2) (?:последних )?стабильн",
    },
    "K08": {
        "придумана дата": (
            r"\b(?:20\d\d|\d{1,2}[./-]\d{1,2}[./-]\d{2,4})\b"
            r"|\b\d{1,2}\s+(?:январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|ноябр|декабр)"
        ),
    },
}


def facts(case, text):
    """Check the control facts, independent of inline citations and typography."""
    value = re.sub(r"\[\d+\]", "", text.lower().replace("ё", "е"))
    value = re.sub(r"[‐‑–—]", "-", value)
    value = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}\b)", "", value)
    value = " ".join(value.split())
    numbers = {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)?", value)}
    missing = [n for n in REQUIRED_NUMBERS.get(case, ()) if n not in numbers]
    for label, pattern in REQUIRED_FACTS[case].items():
        if not re.search(pattern, value):
            missing.append(label)
    for label, pattern in CONTRADICTIONS.get(case, {}).items():
        if re.search(pattern, value):
            missing.append(label)
    return missing


def citation_errors(case, answer, sources):
    """Check citations in the answer, not just documents retrieved in top five."""
    markers = {int(n) for n in re.findall(r"\[(\d+)\]", answer)}
    if not markers or min(markers) < 1 or max(markers) > len(sources):
        return ["нет ссылки или неизвестный номер источника"]
    cited = {}
    for number in markers:
        source = sources[number - 1]
        url = f"/docs/{source['id']}/{source['version']}#{source['anchor']}"
        if number != source["number"] or url != source["url"]:
            return ["ссылка ведёт на другую редакцию или секцию"]
        cited[(source["id"], source["version"])] = source
    if not matches_documents(case, list(cited.values())):
        return ["не процитированы обязательные редакции"]
    return []


def matches_route(expected, response):
    if expected == "quota":
        return response["mode"] == "local" and response["reason"] == "cloud_quota"
    return response["mode"] == expected


def verified_remote(response, provider, model):
    """A CPU fallback or a simulated provider must never certify a live model."""
    return (
        response.get("mode") == "cloud"
        and response.get("reason") == "cloud_available"
        and response.get("provider") == provider
        and response.get("model") == model
        and response.get("calls") == {"cloud": 1, "local": 0}
    )


def matches_documents(case, cards):
    pairs = {card["id"] + "@" + card["version"] for card in cards}
    alternatives = set(case.get("any_of_documents", []))
    return (
        len(cards) == len(pairs) <= 5
        and pairs.issuperset(case.get("required_documents", []))
        and (not alternatives or bool(pairs & alternatives))
    )


def main():
    root = Path(__file__).resolve().parents[1]
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base-url", default="http://127.0.0.1:18081")
    p.add_argument("--portal-token-file", required=True, type=Path)
    p.add_argument(
        "--route",
        choices=["cloud", "local", "quota"],
        required=True,
        help="quota requires a public request served by CPU during a confirmed cloud quota pause",
    )
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--expected-provider", choices=("llm7", "petrsu"))
    p.add_argument("--expected-model")
    p.add_argument("--min-interval", type=int, default=0)
    p.add_argument("--privacy-audit", type=Path, default=root / "evidence/privacy.json")
    p.add_argument(
        "--cases",
        nargs="*",
        help="Run only the named control IDs for a focused recheck",
    )
    args = p.parse_args()
    if args.route == "cloud" and not (args.expected_provider and args.expected_model):
        p.error("Cloud acceptance requires --expected-provider and --expected-model")
    if args.expected_provider == "petrsu" and args.min_interval < 22:
        p.error("Space university requests by at least 22 seconds")
    if args.min_interval < 0:
        p.error("Interval cannot be negative")
    audit = json.loads(args.privacy_audit.read_text(encoding="utf-8"))
    assert (
        audit["status"] == "passed"
        and audit["external_requests"] == 0
        and audit["closed_quote_excluded"]
    )
    allowed = {row["id"]: row for row in audit["control_contexts"]}
    cases = json.loads((root / "control-questions.json").read_text(encoding="utf-8"))
    if args.cases:
        assert set(args.cases) <= {c["id"] for c in cases}
        cases = [c for c in cases if c["id"] in args.cases]
    results = []
    # Allow for MCP, the cloud probe and the full queued CPU budget on a laptop.
    with httpx.Client(timeout=510, trust_env=False, follow_redirects=False) as http:
        login = http.post(
            args.base_url + "/api/login",
            json={
                "token": args.portal_token_file.read_text(encoding="utf-8-sig").strip()
            },
        )
        login.raise_for_status()
        for case in cases:
            if results and args.min_interval:
                time.sleep(args.min_interval)
            body = {
                "query": case["question"],
                "statuses": case["statuses"],
                "private": args.route == "local",
            }
            # Verify the actual MCP snapshot before an allowed public cloud call.
            response = http.post(args.base_url + "/api/search", json=body)
            response.raise_for_status()
            snapshot = response.json()
            proof = allowed[case["id"]]
            assert matches_documents(case, snapshot["cards"])
            assert all(c["visibility"] == "cloud_ok" for c in snapshot["cards"])
            assert proof["generation"] == snapshot["generation"]
            # Pin the independently audited digest at the actual model boundary.
            # A second search can change between the preflight and generation.
            response = http.post(
                args.base_url + "/api/ask",
                json=body,
                headers={"X-Expected-Context-SHA256": proof["context_sha256"]},
            )
            response.raise_for_status()
            data = response.json()
            # Bounded metadata makes a failed comparison diagnosable without
            # exporting the worker log or an unvalidated document snapshot.
            actual_hash = hashlib.sha256(json.dumps(
                data["sources"], ensure_ascii=False, sort_keys=True
            ).encode()).hexdigest()
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.with_name("verification-stage.json").write_text(json.dumps({
                "case": case["id"],
                "generation_matches": data["generation"] == snapshot["generation"],
                "source_hash_matches_response": actual_hash == data["context_sha256"],
                "source_hash_matches_audit": actual_hash == proof["context_sha256"],
                "all_sources_cloud_ok": all(s["visibility"] == "cloud_ok" for s in data["sources"]),
                "source_count": len(data["sources"]),
                "prompt_tokens": data["prompt_tokens"],
                "audited_prompt_tokens": proof["prompt_tokens"],
                "route_matches": matches_route(args.route, data),
            }, indent=2) + "\n", encoding="utf-8")
            assert data["generation"] == snapshot["generation"]
            assert matches_documents(case, data["cards"])
            # Also check the returned bytes independently of the portal's digest.
            assert actual_hash == data["context_sha256"] == proof["context_sha256"]
            assert all(s["visibility"] == "cloud_ok" for s in data["sources"])
            assert 2 <= len(data["sources"]) <= 4
            assert data["prompt_tokens"] == proof["prompt_tokens"] <= 1500
            answer = data.get("answer") or ""
            missing = facts(case["id"], answer)
            missing.extend(citation_errors(case, answer, data["sources"]))
            route_ok = matches_route(args.route, data)
            if args.route == "cloud":
                route_ok = verified_remote(data, args.expected_provider, args.expected_model)
            passed = route_ok and not missing
            # Reports intentionally contain only public control contexts and answers.
            results.append(
                {
                    "id": case["id"],
                    "status": "passed" if passed else "failed",
                    "missing_facts": missing,
                    "expected": case["expected"],
                    **data,
                }
            )
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(
                    {
                        "status": (
                            "failed" if any(r["status"] == "failed" for r in results)
                            else "passed" if len(results) == len(cases)
                            else "incomplete"
                        ),
                        "provider_route": args.route,
                        "cases": results,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            print(
                json.dumps(
                    {
                        "id": case["id"],
                        "status": "passed" if passed else "failed",
                        "route": data["mode"],
                        "reason": data["reason"],
                        "latency_ms": data["latency_ms"],
                        "missing_facts": missing,
                    }
                ),
                flush=True,
            )
    if not all(r["status"] == "passed" for r in results):
        raise SystemExit("One or more factual control checks failed; see the report")


if __name__ == "__main__":
    main()
