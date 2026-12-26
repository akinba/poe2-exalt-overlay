"""PoE 2 çevrimdışı pasif yetenek ağacı geometri yükleyicisi ve sorgu yardımcıları.

Saf Python modülü — Qt bağımlılığı yoktur.
"""

from __future__ import annotations

import json
import math
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .data_updater import resolve_data_file
from .notable_passives import NotablePassive

_ATTR_COLORS: dict[str, str] = {
    "int": "#5BA8FF",
    "dex_int": "#4DD9C8",
    "dex": "#5BE084",
    "str_dex": "#E7B44A",
    "str": "#F06E6E",
    "str_int": "#D488FF",
    "neutral": "#C89B3C",
}

_ATTR_KEYS: dict[str, str] = {
    "int": "int",
    "dex_int": "dex_int",
    "dex": "dex",
    "str_dex": "str_dex",
    "str": "str",
    "str_int": "str_int",
}

# Kategori sınıflandırma anahtar kelimeleri (EN + TR küçük harf alt dizgi eşleşmesi)
_CAT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "spirit": (
        "spirit", "mana", "reservation", "regeneration", "mana regen",
        "ruh", "mana yenilenme", "rezervasyon", "mana kazan", "mana maliyeti",
    ),
    "elem": (
        "fire", "cold", "lightning", "elemental", "shock", "freeze", "chill",
        "ignite", "electrocute", "exposure", "penetration", "trinity",
        "ateş", "soğuk", "yıldırım", "element", "şok", "donma", "dondur",
        "tutuş", "yakma", "delme", "maruziyet",
    ),
    "crit": (
        "critical", "crit ", "attack", "spell", "damage", "physical",
        "projectile", "melee", "weapon", "accuracy", "bleed", "impale",
        "kritik", "saldırı", "büyü", "hasar", "fiziksel", "mermi", "yakın dövüş",
        "silah", "isabet", "kanama",
    ),
    "def": (
        "life", "energy shield", "armour", "evasion", "resistance", "block",
        "stun", "ailment", "deflect", "ward", "recoup", "leech", "guard",
        "yaşam", "can", "enerji kalkan", "zırh", "kaçınma", "direnç", "direnc",
        "blok", "sersemlet", "rahatsızlık", "telafi", "sömür",
    ),
    "util": (
        "movement speed", "attack speed", "cast speed", "skill speed", "speed",
        "chaos", "poison", "minion", "companion", "totem", "curse", "mark",
        "area of effect", "duration", "cooldown", "charm", "flask", "warcry",
        "banner", "presence", "strength", "dexterity", "intelligence", "attributes",
        "hız", "kaos", "zehir", "minyon", "yoldaş", "totem", "lanet", "işaret",
        "etki alanı", "süre", "bekleme", "tılsım", "iksir", "savaş çığlığ",
        "mevcudiyet", "güç", "çeviklik", "zeka", "nitelik", "kuvvet",
    ),
}


@dataclass(frozen=True)
class TreeNode:
    node_id: int
    x: int
    y: int
    kind: str  # "a" (anointable), "k" (keystone), "n" (other notable), "j" (socket), "s" (small), "c" (class start)


@dataclass(frozen=True)
class TreeEdge:
    src_id: int
    dst_id: int
    orbit: int


@dataclass(frozen=True)
class TreeClassRegion:
    key: str
    node_id: int
    x: int
    y: int
    focus_x: float
    focus_y: float
    classes: tuple[str, ...]
    attr: str
    color: str


@dataclass(frozen=True)
class TreeKeystoneInfo:
    node_id: int
    name: str
    stats: tuple[str, ...] = ()


@dataclass(frozen=True)
class PassiveTreeMap:
    version: str
    orbit_radii: tuple[int, ...]
    bounds: tuple[int, int, int, int]
    nodes: dict[int, TreeNode]
    edges: tuple[TreeEdge, ...]
    class_regions: tuple[TreeClassRegion, ...]
    keystones: dict[int, TreeKeystoneInfo]
    anointable_ids: frozenset[int]


def _empty_map() -> PassiveTreeMap:
    return PassiveTreeMap(
        version="",
        orbit_radii=(0, 82, 164, 334, 488, 657, 839, 250, 1076, 1320),
        bounds=(-12800, -12400, 12700, 12700),
        nodes={},
        edges=(),
        class_regions=(),
        keystones={},
        anointable_ids=frozenset(),
    )


def _bundled_tree_map_path() -> Path:
    hot = resolve_data_file("passive_tree_map.json")
    if hot is not None:
        return hot
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "poe2_exalt_overlay" / "data" / "passive_tree_map.json"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / "data" / "passive_tree_map.json"


_LOCK = threading.RLock()
_LOADED = False
_CACHE: PassiveTreeMap | None = None


def _build_class_regions(raw_starts: list[dict]) -> tuple[TreeClassRegion, ...]:
    regions: list[TreeClassRegion] = []
    for item in raw_starts:
        if not isinstance(item, dict):
            continue
        try:
            nid = int(item["id"])
            x = int(item["x"])
            y = int(item["y"])
        except (KeyError, TypeError, ValueError):
            continue
        classes = tuple(str(c).strip() for c in (item.get("classes") or []) if str(c).strip())
        attr = str(item.get("attr") or "neutral").strip()
        color = _ATTR_COLORS.get(attr, _ATTR_COLORS["neutral"])
        key = _ATTR_KEYS.get(attr, attr or f"c_{nid}")
        # Odak noktasını sınıf başlangıcından dışa doğru sektöre kaydır (ağaç diliminin ortası).
        dist = math.hypot(x, y)
        if dist > 1.0:
            focus_r = 5600.0
            focus_x = (x / dist) * focus_r
            focus_y = (y / dist) * focus_r
        else:
            focus_x, focus_y = float(x), float(y)
        regions.append(
            TreeClassRegion(
                key=key,
                node_id=nid,
                x=x,
                y=y,
                focus_x=focus_x,
                focus_y=focus_y,
                classes=classes,
                attr=attr,
                color=color,
            )
        )
    return tuple(regions)


def _parse_map_doc(doc: dict) -> PassiveTreeMap:
    raw_radii = doc.get("orbit_radii") or [0, 82, 164, 334, 488, 657, 839, 250, 1076, 1320]
    orbit_radii = tuple(int(r) for r in raw_radii)

    raw_bounds = doc.get("bounds") or [-12800, -12400, 12700, 12700]
    if isinstance(raw_bounds, list) and len(raw_bounds) == 4:
        bounds = (int(raw_bounds[0]), int(raw_bounds[1]), int(raw_bounds[2]), int(raw_bounds[3]))
    else:
        bounds = (-12800, -12400, 12700, 12700)

    nodes: dict[int, TreeNode] = {}
    anointable: set[int] = set()
    raw_nodes = doc.get("nodes") or {}
    if isinstance(raw_nodes, dict):
        for nid_str, arr in raw_nodes.items():
            if not isinstance(arr, list) or len(arr) < 3:
                continue
            try:
                nid = int(nid_str)
                x = int(arr[0])
                y = int(arr[1])
                kind = str(arr[2])
            except (TypeError, ValueError):
                continue
            nodes[nid] = TreeNode(node_id=nid, x=x, y=y, kind=kind)
            if kind == "a":
                anointable.add(nid)

    edges_list: list[TreeEdge] = []
    raw_edges = doc.get("edges") or []
    if isinstance(raw_edges, list):
        for ent in raw_edges:
            if not isinstance(ent, list) or len(ent) < 2:
                continue
            try:
                src = int(ent[0])
                dst = int(ent[1])
                orb = int(ent[2]) if len(ent) >= 3 else 0
            except (TypeError, ValueError):
                continue
            if src in nodes and dst in nodes:
                edges_list.append(TreeEdge(src_id=src, dst_id=dst, orbit=orb))

    keystones: dict[int, TreeKeystoneInfo] = {}
    raw_ks = doc.get("keystones") or {}
    if isinstance(raw_ks, dict):
        for nid_str, meta in raw_ks.items():
            if not isinstance(meta, dict):
                continue
            try:
                nid = int(nid_str)
            except (TypeError, ValueError):
                continue
            name = str(meta.get("name") or "").strip()
            if not name:
                continue
            stats = tuple(str(s).strip() for s in (meta.get("stats") or []) if str(s).strip())
            keystones[nid] = TreeKeystoneInfo(node_id=nid, name=name, stats=stats)

    regions = _build_class_regions(doc.get("class_starts") or [])
    return PassiveTreeMap(
        version=str(doc.get("version") or ""),
        orbit_radii=orbit_radii,
        bounds=bounds,
        nodes=nodes,
        edges=tuple(edges_list),
        class_regions=regions,
        keystones=keystones,
        anointable_ids=frozenset(anointable),
    )


def load_passive_tree_map() -> PassiveTreeMap:
    global _LOADED, _CACHE
    with _LOCK:
        if _LOADED and _CACHE is not None:
            return _CACHE
        _LOADED = True
        try:
            path = _bundled_tree_map_path()
            if path.is_file():
                doc = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(doc, dict):
                    _CACHE = _parse_map_doc(doc)
                    return _CACHE
        except (OSError, ValueError, TypeError):
            pass
        _CACHE = _empty_map()
        return _CACHE


def reset_passive_tree_map_cache() -> None:
    global _LOADED, _CACHE
    with _LOCK:
        _LOADED = False
        _CACHE = None


def find_nearest_node(
    tree_map: PassiveTreeMap,
    x: float,
    y: float,
    *,
    max_dist: float = 180.0,
    allowed_kinds: Iterable[str] = ("a", "k"),
) -> TreeNode | None:
    allowed = set(allowed_kinds)
    best: TreeNode | None = None
    best_d2 = max_dist * max_dist
    for node in tree_map.nodes.values():
        if node.kind not in allowed:
            continue
        dx = node.x - x
        dy = node.y - y
        d2 = dx * dx + dy * dy
        if d2 <= best_d2:
            # Çakışmada anointable ("a") düğümleri keystone'a göre tercih et.
            if best is not None and d2 == best_d2 and best.kind == "a" and node.kind != "a":
                continue
            best_d2 = d2
            best = node
    return best


def region_for_point(
    tree_map: PassiveTreeMap,
    x: float,
    y: float,
) -> TreeClassRegion | None:
    if not tree_map.class_regions:
        return None
    if abs(x) < 1e-6 and abs(y) < 1e-6:
        return tree_map.class_regions[0]
    pt_ang = math.atan2(x, -y)  # North (0, -1) = 0, saat yönünde artar
    best: TreeClassRegion | None = None
    best_diff = 1e9
    for reg in tree_map.class_regions:
        reg_ang = math.atan2(reg.x, -reg.y)
        diff = abs(pt_ang - reg_ang)
        if diff > math.pi:
            diff = 2.0 * math.pi - diff
        if diff < best_diff:
            best_diff = diff
            best = reg
    return best


def classify_notable_categories(nb: NotablePassive) -> frozenset[str]:
    blob = " ".join(
        (
            nb.name,
            nb.tr_name,
            *nb.stats_en,
            *nb.stats_tr,
        )
    )
    low = (
        blob.replace("İ", "i")
        .replace("I", "ı")
        .lower()
    )
    cats: set[str] = set()
    for cat, kws in _CAT_KEYWORDS.items():
        for kw in kws:
            if kw in low:
                cats.add(cat)
                break
    return frozenset(cats)
