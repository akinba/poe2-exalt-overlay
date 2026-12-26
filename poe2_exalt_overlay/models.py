"""Veri modelleri ve tip tanımları."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Literal


class ModOrigin(str, Enum):
    EXPLICIT = "explicit"
    IMPLICIT = "implicit"
    RUNE = "rune"
    ENCHANT = "enchant"
    FRACTURED = "fractured"
    DESECRATED = "desecrated"
    CRAFTED = "crafted"


@dataclass
class ItemMod:
    raw_text: str
    clean_text: str
    values: list[float] = field(default_factory=list)
    origin: ModOrigin = ModOrigin.EXPLICIT
    affix_type: str | None = None  # "prefix", "suffix", "implicit", "desecrated", etc.
    tier: int | None = None
    mod_name: str | None = None
    roll_min: float | None = None
    roll_max: float | None = None


@dataclass
class WeaponStats:
    phys_dps: float = 0.0
    ele_dps: float = 0.0
    fire_dps: float = 0.0
    cold_dps: float = 0.0
    lightning_dps: float = 0.0
    chaos_dps: float = 0.0
    total_dps: float = 0.0
    pdps_q20: float = 0.0
    total_dps_q20: float = 0.0
    aps: float = 0.0
    crit_chance: float = 0.0


@dataclass
class ArmourStats:
    armour: float = 0.0
    evasion: float = 0.0
    energy_shield: float = 0.0
    block_chance: float = 0.0
    spirit: float = 0.0


@dataclass
class ParsedItem:
    raw_text: str
    item_class: str = ""
    rarity: str = ""  # Normal, Magic, Rare, Unique, Currency, Gem
    name: str = ""
    base_type: str = ""
    item_level: int | None = None
    quality: int = 0
    corrupted: bool = False
    unidentified: bool = False
    mirrored: bool = False
    sanctified: bool = False
    unrevealed_desecrated: bool = False
    stack_size: int = 1
    max_stack: int = 1
    gem_level: int | None = None
    rune_sockets: int = 0
    weapon: WeaponStats | None = None
    armour: ArmourStats | None = None
    mods: list[ItemMod] = field(default_factory=list)
    pseudo_totals: dict[str, float] = field(default_factory=dict)
    listed_price: float | None = None
    listed_currency: str = ""
    listed_note_type: str = ""
    req_level: int | None = None
    req_str: int | None = None
    req_dex: int | None = None
    req_int: int | None = None
    waystone_tier: int | None = None
    monster_level: int | None = None
    waystone_revives: int | None = None
    waystone_pack_size: int | None = None
    waystone_drop_chance: int | None = None
    waystone_magic_monsters: int | None = None
    waystone_rare_monsters: int | None = None
    waystone_rarity: int | None = None
    area_level: int | None = None
    num_trials: int | None = None
    ultimatum_reward: str = ""
    ultimatum_sacrifice: str = ""
    icon_url: str = ""
    socket_icons: list[str] = field(default_factory=list)
    display_properties: list[tuple[str, list[tuple[str, int]]]] = field(default_factory=list)
    note: str = ""
    sec_descr_text: str = ""
    descr_text: str = ""
    flavour_text: list[str] = field(default_factory=list)
    grid_w: int = 1
    grid_h: int = 1

    @property
    def display_title(self) -> str:
        if self.name and self.base_type and self.name != self.base_type:
            return f"{self.name} ({self.base_type})"
        return self.name or self.base_type or self.item_class or "Bilinmeyen Eşya"


@dataclass
class CurrencyRates:
    league: str
    exalted_per_divine: float = 0.0
    exalted_per_chaos: float = 0.0
    currency_to_exalted: dict[str, float] = field(default_factory=dict)
    fetched_at: float = 0.0
    source: str = "poe.ninja"


@dataclass
class EconomyQuote:
    name: str
    base_type: str
    category: str
    exalted_value: float
    divine_value: float
    chaos_value: float
    change_7d: float | None = None
    sparkline: list[float | None] = field(default_factory=list)
    volume_exalted: float | None = None
    listing_count: int | None = None
    corrupted: bool = False
    icon_url: str = ""
    source: str = "poe.ninja"
    variant: str = ""


@dataclass
class TradeFilterRow:
    label: str
    stat_id: str | None = None
    filter_kind: str | None = None  # dps, pdps, edps, crit, aps, ar, ev, es, block, spirit, ilvl, quality, sockets, gem_level, corrupted
    value: float | None = None
    min_val: float | None = None
    max_val: float | None = None
    invert: bool = False
    enabled: bool = False
    origin_tag: str = "EXP"
    tier_tag: str = ""
    note: str = ""
    is_key_mod: bool = False
    is_low_value: bool = False
    option_id: int | None = None
    option_text: str = ""


@dataclass
class TradeListing:
    listing_id: str
    seller: str
    indexed: str
    age_text: str
    original_amount: float
    original_currency: str
    exalted_value: float
    divine_value: float
    sale_type: Literal["securable", "whisper"] = "securable"
    gold_fee: int | None = None
    item_name: str = ""
    item_level: int | None = None
    corrupted: bool = False
    seller_url: str = ""
    parsed_item: ParsedItem | None = None
    hideout_token: str = ""
    whisper_token: str = ""
    whisper_text: str = ""
    continue_token: str = ""
    note: str = ""
    icon_url: str = ""


@dataclass
class TradeActionResult:
    status: Literal[
        "success",
        "in_demand",
        "auth_required",
        "token_expired",
        "no_token",
        "copied_whisper",
        "error",
        "failed",
    ]
    message: str = ""
    continue_token: str = ""
    whisper_text: str = ""
    seller_url: str = ""
    fallback_url: str = ""
    http_status: int = 0


@dataclass
class TradeSearchResult:
    query_id: str
    total: int
    trade_url: str
    listings: list[TradeListing] = field(default_factory=list)
    unique_seller_count: int = 0
    min_exalted: float | None = None
    median_exalted: float | None = None
    max_exalted: float | None = None
    suggested_exalted: float | None = None
    warning: str | None = None
    error: str | None = None
    all_result_ids: list[str] = field(default_factory=list)


@dataclass
class PriceCheckContext:
    item: ParsedItem
    league: str
    rates: CurrencyRates
    economy_quote: EconomyQuote | None = None
    unidentified_candidates: list[EconomyQuote] = field(default_factory=list)
    filter_rows: list[TradeFilterRow] = field(default_factory=list)
    trade_url: str = ""
    mode: Literal["economy", "unique", "trade_rare", "unidentified_unique"] = "trade_rare"


@dataclass
class ShopItemAudit:
    listing_id: str
    tab_name: str
    item: ParsedItem
    listed_amount: float
    listed_currency: str
    listed_exalted: float
    stash_x: int | None = None
    stash_y: int | None = None
    indexed: str = ""
    age_hours: float | None = None
    age_text: str = "?"
    sale_type: Literal["securable", "whisper"] = "securable"
    gold_fee: int | None = None
    market_exalted: float | None = None
    market_source: str = "pending"
    market_sample_size: int = 0
    diff_pct: float | None = None
    verdict: Literal["very_low", "low", "fair", "high", "very_high", "stale", "pending"] = "pending"
    verdict_label: str = "Kıyasla"
    suggested_exalted: float | None = None
    trade_url: str = ""
    stale: bool = False
    note: str = ""


@dataclass
class SoldShopEvent:
    listing_id: str
    title: str
    tab_name: str
    listed_exalted: float
    listed_raw: str
    first_seen: str
    sold_detected_at: str
    duration_hours: float | None = None
    duration_text: str = "?"
    speed_hint: str = ""


@dataclass
class ShopScanResult:
    account_name: str
    league: str
    total_listed: int = 0
    items: list[ShopItemAudit] = field(default_factory=list)
    sold_events: list[SoldShopEvent] = field(default_factory=list)
    tabs: list[str] = field(default_factory=list)
    shop_trade_url: str = ""
    error: str | None = None
    warning: str | None = None


@dataclass
class UpgradeSearchOptions:
    max_budget: float = 20.0
    budget_currency: Literal["exalted_eq", "exalted", "divine", "chaos"] = "exalted_eq"
    max_level: int | None = None
    min_gain_pct: float = 10.0
    primary_metric: Literal["auto", "dps", "pdps", "edps", "defence", "life_res"] = "auto"
    sort_mode: str = "best_in_budget"
    instant_only: bool = True
    include_uniques: bool = True
    same_base_only: bool = False
    name_query: str = ""
    search_mode: Literal["upgrade", "custom"] = "upgrade"
    item_class_override: str = ""
    rarity_filter: Literal["any", "rare", "unique", "magic", "normal", "nonunique"] = "any"
    match_all_mods: bool = False


@dataclass
class UpgradeStatDelta:
    label: str
    current_val: float
    candidate_val: float
    delta: float
    unit: str = ""


@dataclass
class UpgradeCandidate:
    listing: TradeListing
    item: ParsedItem
    primary_label: str
    current_primary: float
    candidate_primary: float
    primary_gain_pct: float | None
    score: float
    deltas: list[UpgradeStatDelta] = field(default_factory=list)
    pros: list[str] = field(default_factory=list)
    cons: list[str] = field(default_factory=list)
    verdict: Literal["big_upgrade", "upgrade", "sidegrade", "uncertain"] = "upgrade"
    verdict_label: str = "Yükseltme"


@dataclass
class UpgradeSearchResult:
    current_item: ParsedItem
    league: str
    query_id: str
    total: int
    trade_url: str
    candidates: list[UpgradeCandidate] = field(default_factory=list)
    warning: str | None = None
    error: str | None = None


@dataclass
class CraftItemAnalysis:
    item: ParsedItem
    item_category: str  # martial_weapon, caster_weapon, armour, shield, jewellery, quiver, jewel, waystone, flask, other
    can_modify_affixes: bool
    can_quality_socket: bool
    is_locked: bool
    lock_reason: str = ""
    max_affixes: int = 0
    occupied_affixes: int = 0
    open_affixes: int = 0
    prefix_count: int = 0
    suffix_count: int = 0
    unknown_side_count: int = 0
    affix_counts_exact: bool = False
    max_quality: int = 0
    current_quality: int = 0
    missing_quality: int = 0
    max_sockets: int = 0
    current_sockets: int = 0
    missing_sockets: int = 0
    filled_rune_mods: int = 0
    has_desecrated: bool = False
    unrevealed_desecrated: bool = False
    has_fractured: bool = False
    has_crafted: bool = False
    item_tier_hint: Literal["leveling", "mid", "endgame"] = "mid"
    damage_profile: str = "unknown"  # physical, elemental, caster, defence, utility, unknown
    highlights: list[str] = field(default_factory=list)


@dataclass
class CraftRecommendation:
    step_order: int
    phase: Literal["immediate", "expand", "abyss", "target", "reroll", "finish"]
    phase_label: str
    currency_name: str
    quantity: int = 1
    unit_price_ex: float | None = None
    total_cost_ex: float | None = None
    risk: Literal["safe", "medium", "high"] = "safe"
    risk_label: str = "Güvenli"
    budget_tier: Literal["budget", "mid", "endgame"] = "budget"
    budget_label: str = "Ekonomik"
    category_tag: str = ""
    action_title: str = ""
    why: str = ""
    warning: str = ""
    synergy_with: str = ""


@dataclass
class CraftPlanResult:
    analysis: CraftItemAnalysis
    budget_mode: Literal["auto", "budget", "mid", "endgame"] = "auto"
    goal: Literal["auto", "phys_dps", "ele_dps", "caster", "defence", "life_res"] = "auto"
    league: str = ""
    rates: CurrencyRates = field(default_factory=lambda: CurrencyRates(league=""))
    verdict_headline: str = ""
    safe_total_ex: float = 0.0
    warnings: list[str] = field(default_factory=list)
    recommendations: list[CraftRecommendation] = field(default_factory=list)
