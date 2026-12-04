"""Portfolio page content: the Shopify demo stores Al-Narjis built.

These are design samples on free Shopify development stores. They have no
real customers, sales, or results, so this module carries no numbers and no
testimonials. Storefront passwords are never stored here: visitors ask for
the access link instead.
"""

from __future__ import annotations

from typing import Any

IMAGE_DIR = "/static/img/portfolio"

_DEMO_STORES: tuple[dict[str, Any], ...] = (
    {
        "key": "wasmi",
        "name_ar": "وَسمي للعبايات",
        "name_en": "Wasmi Abayas",
        "niche_ar": "عبايات",
        "niche_en": "Abayas",
        "desc_ar": "متجر عبايات بواجهة هادئة وأنيقة، وأقسام واضحة للعبايات اليومية والمناسبات.",
        "desc_en": "An abaya store with a calm, elegant front page and clear sections for everyday and occasion wear.",
        "alt_ar": "واجهة متجر وسمي للعبايات: صورة رئيسية لعباءة وتحتها منتجات العبايات اليومية",
        "alt_en": "Wasmi Abayas storefront: a hero photo of an abaya with everyday abaya products below",
        "url": "https://wasmi-abayas.myshopify.com/",
    },
    {
        "key": "majlis",
        "name_ar": "مجلس الأناقة",
        "name_en": "Majlis Al-Anaqa",
        "niche_ar": "ثياب رجالية",
        "niche_en": "Men's thobes",
        "desc_ar": "متجر ثياب وغتر وإكسسوارات رجالية، بتصميم نظيف يبرز تفاصيل كل ثوب.",
        "desc_en": "A store for men's thobes, ghutras and accessories, with a clean design that shows off every detail.",
        "alt_ar": "واجهة متجر مجلس الأناقة: صورة رئيسية لثوب أبيض وتحتها أقسام الأثواب",
        "alt_en": "Majlis Al-Anaqa storefront: a hero photo of a white thobe with the thobes section below",
        "url": "https://majlis-alanaqa.myshopify.com/",
    },
    {
        "key": "sadeem",
        "name_ar": "سديم للعطور",
        "name_en": "Sadeem Perfumes",
        "niche_ar": "عطور وعود",
        "niche_en": "Perfume and oud",
        "desc_ar": "متجر عطور وعود بأقسام للرجال والنساء وللجنسين، وجو فخم يناسب المنتج.",
        "desc_en": "A perfume and oud store with men's, women's and unisex sections, and a premium feel that suits the product.",
        "alt_ar": "واجهة متجر سديم للعطور: صورة رئيسية لزجاجات عطر وتحتها قسم العود",
        "alt_en": "Sadeem Perfumes storefront: a hero photo of perfume bottles with the oud section below",
        "url": "https://sadeem-perfumes-vkloknmd.myshopify.com/",
    },
    {
        "key": "nada",
        "name_ar": "ندى الواحة",
        "name_en": "Nada Al-Waha",
        "niche_ar": "عناية بالبشرة",
        "niche_en": "Skincare",
        "desc_ar": "متجر عناية بالبشرة بأقسام للوجه والسيرومات والكريمات والجسم، بألوان ناعمة ومريحة.",
        "desc_en": "A skincare store with face, serum, cream and body sections, in soft and easy colours.",
        "alt_ar": "واجهة متجر ندى الواحة: صورة رئيسية لقطرة سيروم وتحتها منتجات العناية بالوجه",
        "alt_en": "Nada Al-Waha storefront: a hero photo of a serum dropper with face-care products below",
        "url": "https://nada-alwaha.myshopify.com/",
    },
    {
        "key": "majmar",
        "name_ar": "بيت المجمر",
        "name_en": "Bait Al-Majmar",
        "niche_ar": "بخور وعطور المنزل",
        "niche_en": "Incense and home fragrance",
        "desc_ar": "متجر مباخر وشموع ومعطرات للبيت، بتصميم دافئ يعطي إحساس البيت.",
        "desc_en": "A store for incense burners, candles and home fragrance, with a warm design that feels like home.",
        "alt_ar": "واجهة متجر بيت المجمر: صورة رئيسية لشمعة مضيئة وتحتها قسم المباخر",
        "alt_en": "Bait Al-Majmar storefront: a hero photo of a lit candle with the incense burners section below",
        "url": "https://bait-almajmar.myshopify.com/",
    },
)


def demo_stores() -> list[dict[str, Any]]:
    """The five demo stores, each with its screenshot path."""
    return [{**store, "image": f"{IMAGE_DIR}/{store['key']}.svg"} for store in _DEMO_STORES]
