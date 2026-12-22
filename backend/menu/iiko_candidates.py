import json
import re
import unicodedata
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from .models import LANGUAGES, Product

VOLUME = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(ml|мл|l|л|pet)\b")
HOT = {"hot", "issiq", "горячий", "горячая", "горячее"}
COLD = {"ice", "iced", "cold", "muzli", "холодный", "холодная", "холодное", "айс"}


def normalize(value):
    value = unicodedata.normalize("NFKC", value or "").casefold()
    return tuple(re.findall(r"[^\W_]+", value, re.UNICODE))


def variants(value):
    text = unicodedata.normalize("NFKC", value or "").casefold()
    tokens = set(normalize(text))
    heat = "hot" if tokens & HOT else "cold" if tokens & COLD else None
    match = VOLUME.search(text)
    volume = None
    if match:
        value, unit = match.groups()
        number = float(value.replace(",", "."))
        volume = number if unit in ("ml", "мл") else number * 1000
    return heat, volume


def compatible(local_names, remote_name):
    local_variants = [variants(name) for name in local_names]
    return all(
        remote is None or not known or remote in known
        for index, remote in enumerate(variants(remote_name))
        for known in [{value[index] for value in local_variants if value[index] is not None}]
    )


def identity(names, category, subcategory):
    return tuple(normalize(value) for value in (*names, category, subcategory))


@lru_cache(maxsize=1)
def curated_suggestions():
    source = Path(__file__).with_name("data") / "iiko_mapping_suggestions.json"
    data = json.loads(source.read_text(encoding="utf-8"))
    indexed = defaultdict(list)
    for row in data["products"]:
        indexed[identity(row["names"], row["category"], row["subcategory"])].append(row)
    return data["organization_id"], indexed


def catalog_candidates(snapshot, items):
    manifest_org, manifest = curated_suggestions()
    lookup = {str(item.product_uuid): item for item in items}
    exact_names = defaultdict(dict)
    for item in items:
        if item.product_type == "MODIFIER":
            continue
        for name in (item.name, item.alternate_name):
            if key := normalize(name):
                exact_names[key][item.pk] = item

    products = list(Product.objects.select_related("category", "subcategory").order_by("position", "pk"))
    local_identities = {}
    for product in products:
        local_identities[product.pk] = identity(
            [product.name_uz, product.name_ru, product.name_en], product.category.name_en,
            product.subcategory.name_en if product.subcategory_id else None,
        )
    occurrences = defaultdict(int)
    for key in local_identities.values():
        occurrences[key] += 1

    for product in products:
        key = local_identities[product.pk]
        rows = manifest.get(key, ())
        source = (rows[0] if snapshot and str(snapshot.organization_id) == manifest_org
                  and occurrences[key] == 1 and len(rows) == 1 else None)
        options = {}
        if source:
            for product_id, article, confidence in source["candidates"]:
                item = lookup.get(product_id)
                if item and item.article == article and item.product_type != "MODIFIER":
                    options[item.pk] = (item, confidence)
        excluded = ({candidate[0] for candidate in source["candidates"]} | set(source.get("rejected", ()))
                    if source else set())
        names = [getattr(product, f"name_{lang}") for lang in LANGUAGES]
        for name in names:
            for item in exact_names.get(normalize(name), {}).values():
                if str(item.product_uuid) not in excluded and compatible(names, item.name):
                    confidence = "high" if item.base_price == product.price and occurrences[key] == 1 else "medium"
                    options[item.pk] = (item, confidence)
        matches = list(options.values())
        if not matches:
            classification = "unmatched" if snapshot else "catalog_unavailable"
        elif len(matches) > 1:
            classification = "ambiguous"
        elif source and source["candidates"]:
            # One remaining option from a formerly ambiguous set still requires review.
            classification = "exact" if source["classification"] == "exact" and matches[0][0].base_price == product.price else "probable"
        else:
            classification = "exact" if matches[0][1] == "high" else "probable"
        yield {
            "product": product,
            "classification": classification,
            "variant_review": bool(source and source["variant_review"])
                or len(matches) > 1 or any(item.sizes or item.requires_modifiers for item, _ in matches),
            "note_uz": source["note_uz"] if source else "",
            "options": matches,
        }
