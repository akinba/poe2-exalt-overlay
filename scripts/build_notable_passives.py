#!/usr/bin/env python3
"""Generate bundled poe2_exalt_overlay/data/notable_passives.json.

Sources:
- Exiled-Exchange-2 (MIT): exact Trade2 integer option IDs for ``enchant.stat_2954116742`` (``Allocates #``)
- poe2db.tw/us/Liquid_Emotions & poe2db.tw/tr/Liquid_Emotions: EN/TR names, stat effects, and Liquid Emotion recipes
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "poe2_exalt_overlay" / "data" / "notable_passives.json"
EE2_STATS_URL = (
    "https://raw.githubusercontent.com/Kvan7/Exiled-Exchange-2/master/renderer/public/data/en/stats.ndjson"
)
POE2DB_US_URL = "https://poe2db.tw/us/Liquid_Emotions"
POE2DB_TR_URL = "https://poe2db.tw/tr/Liquid_Emotions"
UA = "PoE2-Exalt-Overlay/1.52.0 (notable_passives builder)"


def _strip_tags(raw: str) -> str:
    txt = re.sub(r"<br\s*/?>", " ", raw or "", flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = html.unescape(txt).replace("\u00a0", " ")
    return " ".join(txt.split()).strip()


def _parse_poe2db_liquid_page(page_html: str) -> dict[str, dict[str, object]]:
    blocks = re.split(r'<div class="col"><div class="d-flex border-top rounded">', page_html)
    out: dict[str, dict[str, object]] = {}
    for blk in blocks[1:]:
        m_link = re.search(
            r'<a class="PassiveSkills"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            blk,
            re.IGNORECASE | re.DOTALL,
        )
        if not m_link:
            continue
        href = html.unescape(m_link.group(1)).strip()
        disp = _strip_tags(m_link.group(2))
        if not href or not disp:
            continue

        oils: list[str] = []
        for oil_raw in re.findall(
            r'<a class="BlightCraftingItems"[^>]*>(.*?)</a>',
            blk,
            re.IGNORECASE | re.DOTALL,
        ):
            oil_name = _strip_tags(oil_raw)
            if oil_name:
                oils.append(oil_name)

        stats: list[str] = []
        for mod_raw in re.findall(
            r'<div class="(?:explicitMod|implicitMod)">(.*?)</div>',
            blk,
            re.IGNORECASE | re.DOTALL,
        ):
            line = _strip_tags(mod_raw)
            if line and line not in stats:
                stats.append(line)

        out[href] = {
            "name": disp,
            "oils": oils,
            "stats": stats,
        }
    return out


def _norm_key(text: str) -> str:
    return " ".join(str(text or "").strip().lower().replace("’", "'").replace("‘", "'").split())


def main() -> None:
    headers = {"User-Agent": UA}
    with httpx.Client(timeout=20.0, follow_redirects=True, headers=headers) as client:
        r_ee2 = client.get(EE2_STATS_URL)
        r_ee2.raise_for_status()
        r_us = client.get(POE2DB_US_URL)
        r_us.raise_for_status()
        r_tr = client.get(POE2DB_TR_URL)
        r_tr.raise_for_status()

    ee2_notables: list[tuple[int, str]] = []
    seen_ids: set[int] = set()
    for ln in r_ee2.text.splitlines():
        if not ln.strip():
            continue
        rec = json.loads(ln)
        if str(rec.get("ref") or "") != "Allocates #":
            continue
        for m in rec.get("matchers") or []:
            s = str(m.get("string") or "").strip()
            val = m.get("value")
            if not s.startswith("Allocates ") or val is None:
                continue
            name = s[len("Allocates ") :].strip()
            opt_id = int(val)
            if not name or opt_id in seen_ids:
                continue
            seen_ids.add(opt_id)
            ee2_notables.append((opt_id, name))

    us_blocks = _parse_poe2db_liquid_page(r_us.text)
    tr_blocks = _parse_poe2db_liquid_page(r_tr.text)

    # Index US entries by normalized English name -> (href, data)
    us_by_name: dict[str, tuple[str, dict[str, object]]] = {}
    for href, info in us_blocks.items():
        us_by_name[_norm_key(str(info["name"]))] = (href, info)

    entries: list[dict[str, object]] = []
    matched_us = 0
    matched_tr = 0
    for opt_id, en_name in sorted(ee2_notables, key=lambda pair: (pair[1].lower(), pair[0])):
        us_hit = us_by_name.get(_norm_key(en_name))
        tr_name = ""
        oils: list[str] = []
        stats_en: list[str] = []
        stats_tr: list[str] = []
        if us_hit is not None:
            matched_us += 1
            href, us_info = us_hit
            oils = list(us_info["oils"])  # type: ignore[arg-type]
            stats_en = list(us_info["stats"])  # type: ignore[arg-type]
            tr_info = tr_blocks.get(href)
            if tr_info is not None:
                matched_tr += 1
                cand_tr = str(tr_info["name"] or "").strip()
                if cand_tr and _norm_key(cand_tr) != _norm_key(en_name):
                    tr_name = cand_tr
                stats_tr = list(tr_info["stats"])  # type: ignore[arg-type]

        item: dict[str, object] = {
            "id": opt_id,
            "name": en_name,
        }
        if tr_name:
            item["tr_name"] = tr_name
        if oils:
            item["oils"] = oils
        if stats_en:
            item["stats_en"] = stats_en
        if stats_tr and stats_tr != stats_en:
            item["stats_tr"] = stats_tr
        entries.append(item)

    payload = {
        "stat_id": "enchant.stat_2954116742",
        "explicit_stat_id": "explicit.stat_2954116742",
        "notables": entries,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    print(
        f"Wrote {len(entries)} notables to {OUT_PATH} "
        f"(US matched={matched_us}, TR matched={matched_tr}, size={OUT_PATH.stat().st_size} bytes)"
    )


if __name__ == "__main__":
    main()
