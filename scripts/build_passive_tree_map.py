#!/usr/bin/env python3
"""PathOfBuilding-PoE2 (1.0) pasif yetenek ağacı verisinden kompakt çevrimdışı
geometri haritası (poe2_exalt_overlay/data/passive_tree_map.json) üretir.

Kritik indeksleme kuralları (PoB2 tree.json doğrulandı):
- tree["groups"] 1-tabanlı Lua tablosundan export edilmiş 0-tabanlı bir listedir:
  node["group"] -> groups[int(g_id) - 1]
- orbit (0..9), orbitRadii, orbitAnglesByOrbit[orbit][orbitIndex] 0-tabanlıdır.
- Kenarlarda conn["orbit"] işaretinin anlamı kaynak->hedef yönüne bağlıdır;
  yönsüz tekilleştirme yapılırken ilk karşılaşılan (src_id, dst_id, orbit) yönü korunur.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_TREE_URL = (
    "https://raw.githubusercontent.com/PathOfBuildingCommunity/"
    "PathOfBuilding-PoE2/dev/src/TreeData/1_0/tree.json"
)
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_NOTABLES_PATH = REPO_ROOT / "poe2_exalt_overlay" / "data" / "notable_passives.json"
DEFAULT_OUT_PATH = REPO_ROOT / "poe2_exalt_overlay" / "data" / "passive_tree_map.json"


def _fetch_tree_json(url: str) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "poe2-exalt-overlay-tree-builder/1.0"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _infer_attr(classes: list[str]) -> tuple[str, float]:
    cls_set = {c.lower() for c in classes}
    if "witch" in cls_set or "sorceress" in cls_set:
        return "int", 0.0
    if "monk" in cls_set or "shadow" in cls_set:
        return "dex_int", 60.0
    if "ranger" in cls_set or "huntress" in cls_set:
        return "dex", 120.0
    if "mercenary" in cls_set or "duelist" in cls_set:
        return "str_dex", 180.0
    if "warrior" in cls_set or "marauder" in cls_set:
        return "str", 240.0
    if "druid" in cls_set or "templar" in cls_set:
        return "str_int", 300.0
    return "neutral", 0.0


def build_map_data(
    tree: dict[str, Any],
    notables_doc: dict[str, Any],
    source: str,
) -> dict[str, Any]:
    constants = tree.get("constants") or {}
    orbit_radii: list[int] = [
        int(round(r)) for r in (constants.get("orbitRadii") or [0, 82, 164, 334, 488, 657, 839, 250, 1076, 1320])
    ]
    orbit_angles: list[list[float]] = constants.get("orbitAnglesByOrbit") or []

    groups_raw = tree.get("groups")
    if isinstance(groups_raw, dict):
        # Güvenlik: ileride dict gelirse 1-tabanlı anahtarla eriş.
        def get_group(g_id: Any) -> dict[str, Any] | None:
            g = groups_raw.get(str(g_id))
            return g if isinstance(g, dict) else None
    elif isinstance(groups_raw, list):
        def get_group(g_id: Any) -> dict[str, Any] | None:
            try:
                idx = int(g_id) - 1
            except (TypeError, ValueError):
                return None
            if 0 <= idx < len(groups_raw):
                g = groups_raw[idx]
                return g if isinstance(g, dict) else None
            return None
    else:
        raise ValueError("Unsupported tree['groups'] structure")

    anointable_ids: set[int] = set()
    for ent in (notables_doc.get("notables") or []):
        if isinstance(ent, dict) and "id" in ent:
            anointable_ids.add(int(ent["id"]))

    raw_nodes: dict[str, Any] = tree.get("nodes") or {}
    nodes_out: dict[str, list[Any]] = {}
    keystones_out: dict[str, dict[str, Any]] = {}
    class_starts: list[dict[str, Any]] = []
    matched_anoints: set[int] = set()
    min_x = min_y = 10**9
    max_x = max_y = -10**9

    for nid_str, nd in raw_nodes.items():
        if nid_str == "root" or not isinstance(nd, dict):
            continue
        if nd.get("ascendancyName") or nd.get("isOnlyImage") or nd.get("isProxy"):
            continue
        g_id = nd.get("group")
        if g_id is None:
            continue
        g = get_group(g_id)
        if g is None or g.get("isProxy"):
            continue
        try:
            nid = int(nid_str)
            orbit = int(nd.get("orbit", 0))
            orbit_idx = int(nd.get("orbitIndex", 0))
            gx = float(g["x"])
            gy = float(g["y"])
        except (KeyError, TypeError, ValueError):
            continue

        if 0 <= orbit < len(orbit_radii):
            radius = float(orbit_radii[orbit])
        else:
            radius = 0.0
        angle = 0.0
        if 0 <= orbit < len(orbit_angles) and 0 <= orbit_idx < len(orbit_angles[orbit]):
            angle = float(orbit_angles[orbit][orbit_idx])

        x = int(round(gx + radius * math.sin(angle)))
        y = int(round(gy - radius * math.cos(angle)))

        classes = [str(c).strip() for c in (nd.get("classesStart") or []) if str(c).strip()]
        if nid in anointable_ids:
            kind = "a"
            matched_anoints.add(nid)
        elif classes:
            kind = "c"
            attr, sector_deg = _infer_attr(classes)
            class_starts.append({
                "id": nid,
                "x": x,
                "y": y,
                "classes": classes,
                "attr": attr,
                "sector_deg": sector_deg,
            })
        elif nd.get("isKeystone"):
            kind = "k"
        elif nd.get("isJewelSocket"):
            kind = "j"
        elif nd.get("isNotable"):
            kind = "n"
        else:
            kind = "s"

        nodes_out[str(nid)] = [x, y, kind]
        if kind in ("k", "n", "c"):
            nm = str(nd.get("name") or "").strip()
            stats = [str(s).strip() for s in (nd.get("stats") or []) if str(s).strip()]
            if nm:
                entry: dict[str, Any] = {"name": nm}
                if stats:
                    entry["stats"] = stats
                keystones_out[str(nid)] = entry

        if x < min_x:
            min_x = x
        if x > max_x:
            max_x = x
        if y < min_y:
            min_y = y
        if y > max_y:
            max_y = y

    missing = sorted(anointable_ids - matched_anoints)
    if missing:
        raise RuntimeError(
            f"Anointable notable mismatch: {len(matched_anoints)}/{len(anointable_ids)} matched; "
            f"missing sample: {missing[:10]}"
        )

    # Kenarları tekilleştirirken ilk karşılaşılan (src -> dst) yönünü ve orbit işaretini koru.
    seen_edges: set[tuple[int, int]] = set()
    edges_out: list[list[int]] = []
    valid_ids = set(nodes_out.keys())

    for nid_str in sorted(raw_nodes.keys(), key=lambda s: int(s) if s.isdigit() else 10**12):
        if nid_str not in valid_ids:
            continue
        nd = raw_nodes[nid_str]
        if not isinstance(nd, dict):
            continue
        src_id = int(nid_str)
        conns = nd.get("connections")
        if isinstance(conns, list) and conns:
            for c in conns:
                if not isinstance(c, dict) or "id" not in c:
                    continue
                dst_str = str(c["id"])
                if dst_str not in valid_ids or dst_str == nid_str:
                    continue
                dst_id = int(dst_str)
                pair = (min(src_id, dst_id), max(src_id, dst_id))
                if pair in seen_edges:
                    continue
                seen_edges.add(pair)
                try:
                    c_orb = int(c.get("orbit", 0))
                except (TypeError, ValueError):
                    c_orb = 0
                edges_out.append([src_id, dst_id, c_orb])
        else:
            for out_id in (nd.get("out") or []):
                dst_str = str(out_id)
                if dst_str not in valid_ids or dst_str == nid_str:
                    continue
                dst_id = int(dst_str)
                pair = (min(src_id, dst_id), max(src_id, dst_id))
                if pair in seen_edges:
                    continue
                seen_edges.add(pair)
                edges_out.append([src_id, dst_id, 0])

    # Sektör açısına göre deterministik sıralama (INT K->NE->SE->S->SW->NW).
    class_starts.sort(key=lambda item: float(item["sector_deg"]))

    # Kenar uzunluk istatistikleri (doğrulama çıktısı)
    lengths = sorted(
        math.hypot(
            nodes_out[str(b)][0] - nodes_out[str(a)][0],
            nodes_out[str(b)][1] - nodes_out[str(a)][1],
        )
        for a, b, _orb in edges_out
    )
    curved = sum(1 for _a, _b, orb in edges_out if orb != 0)
    print(
        f"nodes={len(nodes_out)} anoint={len(matched_anoints)}/{len(anointable_ids)} "
        f"edges={len(edges_out)} curved={curved} class_starts={len(class_starts)} "
        f"keystones_meta={len(keystones_out)} "
        f"bounds=[{min_x},{min_y},{max_x},{max_y}]"
    )
    if lengths:
        p50 = lengths[len(lengths) // 2]
        p95 = lengths[int(len(lengths) * 0.95)]
        print(f"edge_len p50={p50:.1f} p95={p95:.1f} max={lengths[-1]:.1f}")

    return {
        "version": str(tree.get("tree") or "1.0"),
        "source": source,
        "orbit_radii": orbit_radii,
        "bounds": [min_x, min_y, max_x, max_y],
        "class_starts": class_starts,
        "nodes": {k: nodes_out[k] for k in sorted(nodes_out.keys(), key=int)},
        "edges": edges_out,
        "keystones": {k: keystones_out[k] for k in sorted(keystones_out.keys(), key=int)},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build offline PoE 2 passive tree map JSON")
    parser.add_argument("--tree-json", type=Path, default=None, help="Local PoB2 tree.json path")
    parser.add_argument("--url", type=str, default=DEFAULT_TREE_URL, help="Remote PoB2 tree.json URL")
    parser.add_argument("--notables", type=Path, default=DEFAULT_NOTABLES_PATH, help="notable_passives.json path")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_PATH, help="Output passive_tree_map.json path")
    args = parser.parse_args(argv)

    if args.tree_json is not None:
        tree = json.loads(args.tree_json.read_text(encoding="utf-8"))
        source = str(args.tree_json)
    else:
        tree = _fetch_tree_json(args.url)
        source = args.url

    notables_doc = json.loads(args.notables.read_text(encoding="utf-8"))
    out_doc = build_map_data(tree, notables_doc, source)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(out_doc, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    args.out.write_text(raw, encoding="utf-8")
    print(f"Wrote {args.out} ({len(raw.encode('utf-8')) / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
