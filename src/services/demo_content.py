from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from src.services import catalog
from src.utils.logger import get_logger

logger = get_logger(__name__)

_DEMO_DIR = Path(__file__).resolve().parents[2] / "content" / "demo"


_LABEL_AR = "نموذج توضيحي — بيانات تجريبية لأغراض العرض فقط"
_LABEL_EN = "Illustrative sample — demo data for display purposes only"


def _read_demo_file(package_key: str) -> dict | None:
    path = _DEMO_DIR / f"{package_key}.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error("Failed to read demo content '%s': %s", path, exc)
        return None
    if not isinstance(data, dict) or data.get("demo") is not True:
        logger.error("Demo content '%s' is not marked as demo data", path)
        return None
    return data


def _fallback_employee(slug: str) -> dict:
    emp = catalog.get_employee(slug) or {}
    intro_ar = (emp.get("intro_ar") or emp.get("title_ar") or slug).strip()
    intro_en = (emp.get("intro_en") or emp.get("title_en") or slug).strip()
    return {
        "steps_ar": ["قراءة الطلب", "تحليل الاحتياج", "إعداد المسودة", "مراجعة الوضوح"],
        "steps_en": ["Reading the request", "Analysing the need", "Drafting the output", "Reviewing clarity"],
        "sample_ar": f"{intro_ar}\n\n{_LABEL_AR}",
        "sample_en": f"{intro_en}\n\n{_LABEL_EN}",
    }


def _compose_package_demo(package_key: str) -> dict | None:
    """Build a pricing-tier demo from the existing domain files plus catalog intros."""
    if package_key not in catalog.PACKAGES:
        return None
    employees: dict[str, dict] = {}
    for domain_key in catalog.DOMAINS:
        data = _read_demo_file(domain_key) or {}
        for slug, entry in (data.get("employees") or {}).items():
            if isinstance(entry, dict) and slug not in employees:
                employees[slug] = entry
    team = {}
    for slug in catalog.get_team(package_key):
        team[slug] = employees.get(slug) or _fallback_employee(slug)
    return {
        "demo": True,
        "package": package_key,
        "label_ar": _LABEL_AR,
        "label_en": _LABEL_EN,
        "employees": team,
    }


@lru_cache(maxsize=None)
def _load(package_key: str) -> dict | None:
    data = _read_demo_file(package_key)
    if data is not None:
        return data
    composed = _compose_package_demo(package_key)
    if composed is not None:
        return composed
    logger.warning("Demo content missing for package '%s' at %s", package_key, _DEMO_DIR / f"{package_key}.json")
    return None


def clear_cache() -> None:
    _load.cache_clear()


def get_package_demo(package_key: str) -> dict | None:
    if package_key not in catalog.DOMAINS and package_key not in catalog.PACKAGES:
        return None
    return _load(package_key)


def get_demo_label(package_key: str) -> dict:
    data = _load(package_key) or {}
    return {
        "is_demo": True,
        "label_ar": data.get("label_ar", "نموذج توضيحي — بيانات تجريبية"),
        "label_en": data.get("label_en", "Illustrative sample — demo data"),
    }


def get_employee_demo(package_key: str, slug: str) -> dict | None:
    data = _load(package_key)
    if not data:
        return None
    entry = (data.get("employees") or {}).get(slug)
    if not isinstance(entry, dict):
        return None
    return {
        "steps_ar": entry.get("steps_ar") or [],
        "steps_en": entry.get("steps_en") or [],
        "sample_ar": entry.get("sample_ar", ""),
        "sample_en": entry.get("sample_en", ""),
    }


def get_package_detail(package_key: str) -> dict | None:
    if package_key in catalog.DOMAINS:
        tier = catalog.PACKAGES[catalog.resolve_tier(package_key)]
        pkg = {**catalog.DOMAINS[package_key], "price": tier["price"], "amount": tier["amount"]}
        slugs = catalog.DOMAIN_TEAMS[package_key]
    elif package_key in catalog.PACKAGES:
        pkg = catalog.PACKAGES[package_key]
        slugs = catalog.get_team(package_key)
    else:
        return None

    names = {slug: (catalog.get_employee(slug) or {}).get("title_ar", slug) for slug in slugs}

    team = []
    for identity in catalog.team_with_identity(slugs, names):
        demo = get_employee_demo(package_key, identity["slug"]) or {}
        team.append({**identity, **demo})

    return {
        **get_demo_label(package_key),
        "key": package_key,
        "name": pkg["name"],
        "name_en": pkg["name_en"],
        "price": pkg["price"],
        "tagline": pkg["tagline"],
        "tagline_en": pkg["tagline_en"],
        "amount": pkg["amount"],
        "team_size": len(team),
        "team": team,
    }
