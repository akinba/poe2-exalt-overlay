"""Uygulama sürüm notları (TR/EN/ZH) ve GitHub Release Markdown dönüştürücüleri."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

from .i18n import get_language


@dataclass(frozen=True)
class ChangelogEntry:
    version: str
    date: str
    title: dict[str, str]
    features: dict[str, list[str]] = field(default_factory=dict)
    fixes: dict[str, list[str]] = field(default_factory=dict)
    security: dict[str, list[str]] = field(default_factory=dict)


CHANGELOG_ENTRIES: tuple[ChangelogEntry, ...] = (
    ChangelogEntry(
        version="1.55.2",
        date="2026-12-26",
        title={
            "tr": "PoE 2 1.0 Desecrated/Fractured Mod Tanıma ve Açılmamış Mod Düzeltmesi",
            "en": "PoE 2 1.0 Desecrated/Fractured Mod Detection & Unrevealed Fix",
            "zh": "PoE 2 1.0 亵渎/分裂词缀识别与未揭晓误报修复",
        },
        fixes={
            "tr": [
                "**Yanlış \"Açılmamış Desecrated Modifier\" Uyarısı Düzeltildi**: PoE 2 1.0 Trade2 API'de açılmış `desecrated`, `fractured`, `crafted` ve `mutated` modlar `explicitMods` içinde `flags` / `domain` nesneleriyle döndüğünden artık doğru şekilde sınıflandırılır (`[DESEC]` yeşil, `Fractured` altın) ve tüm modları açılmış eşyalar yanlışlıkla *\"Well of Souls bekliyor\"* olarak işaretlenmez.",
                "`veiledMods`, `veiled: true` ve tekil `Unrevealed`/`Desecrated Prefix/Suffix` satırları doğru şekilde tespit edilmeye devam eder; *The Unborn Lich* gibi eşsiz eşyalardaki `\"Desecrated Modifier magnitudes\"` modları korunur.",
                "`mutatedMods` dizisi ve doğrudan `entry[\"mods\"][0][\"tier\"]` tier bilgisi eklendi.",
            ],
            "en": [
                "**Fixed False \"Unrevealed Desecrated Modifier\" Banner**: PoE 2 1.0 Trade2 API returns revealed `desecrated`, `fractured`, `crafted`, and `mutated` mods inside `explicitMods` with `flags`/`domain` metadata; `parse_trade_api_item` now classifies them properly (green `[DESEC]`, gold `Fractured`) and no longer marks revealed items as awaiting the Well of Souls.",
                "Continued detecting truly unrevealed items via `veiledMods`, `veiled: true`, and exact placeholder lines (`Desecrated Prefix/Suffix`, `Veiled Prefix/Suffix`) without misclassifying Unique mods like `\"Desecrated Modifier magnitudes\"`.",
                "Added `mutatedMods` support and direct `entry[\"mods\"][0][\"tier\"]` tier extraction.",
            ],
            "zh": [
                "**修复误报“未揭晓亵渎词缀”提示**：PoE 2 1.0 Trade2 API 将已揭晓的 `desecrated`、`fractured`、`crafted` 与 `mutated` 词缀放在 `explicitMods` 中并通过 `flags`/`domain` 标注；现已正确分类（绿色 `[DESEC]`、金色 `Fractured`），不再把已揭晓物品误标为等待灵魂之井。",
                "继续通过 `veiledMods`、`veiled: true` 与精确占位文本识别真正未揭晓的词缀，且不会误伤暗金词缀 `\"Desecrated Modifier magnitudes\"`。",
                "新增 `mutatedMods` 数组支持以及直接从 `entry[\"mods\"][0][\"tier\"]` 读取阶数。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.55.1",
        date="2026-12-26",
        title={
            "tr": "Saqawal Efektif DPS ve Aldur Element Dönüştürücü Rune İyileştirmeleri",
            "en": "Saqawal Effective DPS & Aldur Element-Transform Rune Refinements",
            "zh": "Saqawal 等效 DPS 与 Aldur 元素转换符文优化",
        },
        features={
            "tr": [
                "**`Saqawal's Rune of the Sky` Efektif DPS ve Meta Sıralaması**: `\"of all Elements\"` kalıbı 3 element × oran (**silahlarda +%15**, **Wand/Staff'ta +%21 efektif DPS**) olarak hesaplanır; `fire`/`cold`/`lightning`/`ele` etiketleriyle Build DNA sıralamasına ve `weapon`/`wand`/`staff` meta listesine eklendi.",
                "**Aldur Element Dönüştürücü Rune Desteği**: `Ire of Aldur`, `Breath of Aldur`, `Passion of Aldur` ve `Betrayal of Aldur` artık eşyadaki eşleşen modlara göre **`Fire → Lightning`** benzeri dönüşüm özeti gösterir ve uyumlu Build DNA'da `★` ile üst sıralara önerilir.",
                "Wand ve Staff gibi büyücü silahlarında yerel olmayan `Gain #% as Extra Damage` etkileri artık `~+%21 Extra Dmg` önizlemesi ve skor katkısı üretir.",
            ],
            "en": [
                "**`Saqawal's Rune of the Sky` Effective DPS & Meta Ranking**: `\"of all Elements\"` is now calculated across all 3 elements (**+15% eff. DPS on weapons**, **+21% on Wands/Staves**), tagged with `fire`/`cold`/`lightning`/`ele`, and added to `weapon`/`wand`/`staff` meta sets.",
                "**Aldur Element-Transform Runes**: `Ire`, `Breath`, `Passion`, and `Betrayal of Aldur` now display clear transform summaries (e.g. **`Fire → Lightning`**), receive matching Build DNA priority boosts (`★`), and properly reflect `transform` tags.",
                "Added caster Extra-Damage delta previews (`~+21% Extra Dmg`) and ranking boosts for Wands and Staves.",
            ],
            "zh": [
                "**`Saqawal's Rune of the Sky` 等效 DPS 与热门排序**：正确按三元素合计计算 `\"of all Elements\"`（**武器 +15%**，**法杖/魔杖 +21% 等效 DPS**），补齐 `fire`/`cold`/`lightning`/`ele` 标签并加入 `weapon`/`wand`/`staff` 热门列表。",
                "**Aldur 元素转换符文识别**：`Ire`、`Breath`、`Passion` 与 `Betrayal of Aldur` 现可显示直观转换摘要（如 **`Fire → Lightning`**），在匹配流派 DNA 时获得优先推荐（`★`）。",
                "为法杖和魔杖增加非本地 `Gain #% as Extra Damage` 的 `~+21% Extra Dmg` 预览与评分加成。",
            ],
        },
        fixes={
            "tr": [
                "**Kalıcı `Socket-bound` ve Rare-Only Uyarısı**: `Socket-bound` uyarı metni *\"çıkarılamaz VE başka öğeyle değiştirilemez (kalıcıdır)\"* olarak düzeltildi; Aldur dönüştürücü Rune'lar Rare olmayan eşyalarda **`Sadece Rare`** uyarısı verip geriye düşürülür.",
                "`_estimate_extra_pct()` artık koşullu (`per ...`) veya yoldaş/minyon satırlarını yanlışlıkla silah DPS'ine eklemiyor.",
            ],
            "en": [
                "**Accurate `Socket-bound` & Rare-Only Warnings**: Updated `Socket-bound` warnings to reflect that socket-bound items cannot be extracted OR overwritten (permanent), and gated Aldur transform runes with a Rare-only warning and ranking penalty on non-Rare items.",
                "Tightened `_estimate_extra_pct()` to ignore conditional (`per ...`) and non-self (`Minions/Companions`) lines.",
            ],
            "zh": [
                "**修正永久 `Socket-bound` 与仅限稀有警告**：更新提示说明 `Socket-bound` 物品既无法取出也无法被覆盖替换，并为非稀有物品上的 Aldur 转换符文增加 `仅限 Rare` 警告与降权。",
                "收紧 `_estimate_extra_pct()`，忽略条件型（`per ...`）及非自身（召唤/伙伴）词缀。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.55.0",
        date="2026-12-26",
        title={
            "tr": "Build DNA, Çift Modlu Craft ve Soketlenebilir Simülatörü (Runes / Soul Cores / Idols / Abyssal Eyes)",
            "en": "Build DNA, Dual-Mode Craft & Socketables Simulator (Runes / Soul Cores / Idols / Abyssal Eyes)",
            "zh": "流派 DNA、双模式做装与镶嵌模拟器（符文 / 灵魂核心 / 神像 / 深渊之眼）",
        },
        features={
            "tr": [
                "**Build DNA (Craft & Soket Yönü)**: Build sekmesine Hasar Tipi (`Fiziksel`, `Ateş`, `Soğuk`, `Yıldırım`, `Kaos`), Oyun Stili (`Hit`, `Crit`, `Bleed`, `Ignite`, `Poison`, `Freeze`, `Shock`, `Spell`, `Minion`, `Totem`, `Shaman Bonded`) ve Savunma Katmanı (`Life`, `Armour`, `Evasion`, `ES`) çoklu seçim kartı eklendi. Önayarlar, donanım senkronizasyonu ve PoB2 XML içe aktarımı DNA'yı otomatik doldurur.",
                "**Çift Modlu Craft Danışmanı**: Craft sekmesinin üst çubuğuna **`🛡 Benim Buildim`** (varsayılan) ve **`🎯 Eşya Hedefi`** geçişi eklendi. Aktif DNA çipi Build sekmesine tek tıkla gider; uyumsuz eşyalarda tek tıkla `Eşya Hedefine Geç` uyarısı çıkar.",
                "**Soketler & Simülatör (319 Çevrimdışı Öğe)**: Tüm PoE 2 `Rune`, `Soul Core`, `Idol` ve `Abyssal Eye` verileri `socketables.json` (181 KB) ile paketlendi; `Idols` canlı fiyat kategorilerine alındı ve göreli ikon URL'leri normalize edildi. İnteraktif simülatör slot 1–3, `+1 Vaal Soket`, `Q20 Varsay`, `Shaman Bonded`, canlı Δ DPS/Def, Ex/Div toplam maliyet ve `Limit: 1` / `AncientAugment` / `Socket-bound` / `Req Lv` / `Corrupted` uyarılarını gösterir.",
                "**Genişletilmiş Craft Önerileri & Faction Omenleri**: Catalyst'ler (`Tul's`, `Esh's`, `Chayula's`), Essence'ler (`Flames`, `Ice`, `Electricity`) ve elementel Rune'lar Build DNA hedeflerine bağlandı. Craft planına bütçe çift sayımı yapmayan en iyi 2 `Soul Core` / `Idol` / `Abyssal Eye` alternatifi eklendi.",
            ],
            "en": [
                "**Build DNA (Craft & Socket Direction)**: Added a multi-select Build DNA card on the Build tab covering Damage Types, Playstyle Tags (incl. `Shaman Bonded`), and Defence Layers. Starter presets, equipped-gear sync, and PoB2 XML import populate DNA automatically while preserving manual edits.",
                "**Dual-Mode Craft Advisor**: Added a **`🛡 My Build`** (default) / **`🎯 Item Goal`** toggle and clickable DNA pill to the Craft tab, plus a mismatch warning banner with one-click switching to Item Goal for flipping, selling, or alt items.",
                "**Sockets & Simulator (319 Offline Items)**: Bundled all PoE 2 `Runes`, `Soul Cores`, `Idols`, and `Abyssal Eyes` in `socketables.json` (181 KB), promoted `Idols` to core live exchange categories, and normalized relative icon URLs. The interactive simulator supports slots 1–3, `+1 Vaal Socket`, `Assume Q20`, `Shaman Bonded`, exact Δ DPS/Defence, Ex/Div totals, and `Limit: 1` / `AncientAugment` / `Socket-bound` / `Req Lv` / `Corrupted` warnings.",
                "**Expanded Build-Aware Craft Plan & Faction Omens**: Expanded Catalysts (`Tul's`, `Esh's`, `Chayula's`), Essences (`Flames`, `Ice`, `Electricity`), and elemental Runes, and added top-2 `socket_alt` recommendations without double-counting `safe_total_ex`.",
            ],
            "zh": [
                "**流派 DNA（做装与镶嵌方向）**：在 Build 标签页新增伤害类型、流派标签（含 `Shaman Bonded`）和防御层多选卡片；预设、装备同步和 PoB2 XML 导入可自动识别并保留手动选择。",
                "**双模式做装顾问**：在做装标签页新增 **`🛡 我的流派`**（默认） / **`🎯 物品目标`** 切换与可点击 DNA 摘要徽章，并在物品与流派明显不匹配时提供一键切换提示。",
                "**镶嵌与模拟器（319 件离线数据）**：打包全部 PoE 2 `Rune`、`Soul Core`、`Idol` 与 `Abyssal Eye`（`socketables.json`，181 KB），将 `Idols` 移入核心实时物价分类并标准化图标 URL。支持 1–3 槽位模拟、`+1 瓦尔插槽`、`按 Q20 计算`、`Shaman Bonded`、实时 Δ DPS/防御、Ex/Div 造价及 `Limit: 1` / `AncientAugment` / `Socket-bound` / 等级 / 腐化警告。",
                "**扩展做装催化剂、精华与阵营预兆**：新增 `Tul's`、`Esh's`、`Chayula's` 催化剂、`Flames`/`Ice`/`Electricity` 精华与元素符文映射，并在不重复计入基础预算的前提下展示前 2 个镶嵌备选方案。",
            ],
        },
        fixes={
            "tr": [
                "**Abyss Faction Omen iLvl 65+ Kapısı ve Zamanlama Uyarısı**: `Omen of the Liege`, `Omen of the Sovereign` ve `Omen of the Blackblooded` artık `iLvl < 65` eşyalarda önerilmez ve tüm önerilere \"Well of Souls açılışında değil, kemiği uygulamadan ÖNCE sağ tıkla aktif edin\" uyarısı eklendi.",
                "Dolu soketlerde (`2/2`) bile yeni Rune/Core üzerine yazma seçeneğinin gizlenmemesi sağlandı ve `effective_sockets` ile 3 soketli eşyalar desteklendi.",
                "Hot-data klasöründen `PermissionError` alındığında `socketables.py` paketli `socketables.json` dosyasına güvenli şekilde geri döner.",
            ],
            "en": [
                "**Abyss Faction Omen iLvl 65+ Gate & Timing Warning**: `Omen of the Liege`, `Omen of the Sovereign`, and `Omen of the Blackblooded` are now suppressed on items below `iLvl 65` (with an explanatory note on the bone step) and carry a warning to activate BEFORE applying the bone, not at the Well of Souls reveal.",
                "Fixed Craft Advisor hiding socketable options when sockets are already filled (`2/2`) and used `effective_sockets` to support 3-socket exceptional / Vaal-socketed items.",
                "Hardened `socketables.py` `_bundled_data_path()` against `PermissionError` so bundled `socketables.json` loads reliably when hot-data is unreadable.",
            ],
            "zh": [
                "**深渊阵营预兆物等 65+ 限制与时机提示**：低于 `iLvl 65` 的物品不再推荐 `Omen of the Liege / Sovereign / Blackblooded`（并在骨头步骤中提示原因），所有阵营预兆均附带“请在使用骨头前右键激活，灵魂之井揭晓时不会消耗”的警告。",
                "修复插槽已满（`2/2`）时隐藏镶嵌建议的问题，并使用 `effective_sockets` 支持 3 槽物品。",
                "加固 `socketables.py` 热数据读取，遇到 `PermissionError` 时自动回退到内置 `socketables.json`。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.54.0",
        date="2026-12-26",
        title={
            "tr": "Görsel Etkileşimli Pasif Yetenek Ağacı Anoint Seçici",
            "en": "Visual Interactive Passive Skill Tree Anoint Picker",
            "zh": "可视化交互天赋树涂油选择器",
        },
        features={
            "tr": [
                "Yükseltme Bul'daki Anoint satırına (`✦ Herhangi` ve `📋 Pasif Yapıştır` arasına) **`🌳 Ağaçtan Seç`** butonu eklendi; ayrıca Canlı Arama Stüdyosu (`SharedStatFilterRow`) `Allocates #` satırına kompakt **`🌳`** butonu eklendi.",
                "PoE 2 1.0 Pasif Yetenek Ağacı geometrisi (4.515 düğüm, 5.199 eğrisel PoB2 bağlantısı, **960/960 anointable Notable**, 6 sınıf başlangıç bölgesi ve Keystone bilgi etiketleri) tamamen çevrimdışı olarak `passive_tree_map.json` (213 KB) içinde paketlendi ve sıcak veri yenilemesine bağlandı.",
                "`PassiveTreePickerDialog` tuvalinde fareyle sürükleme (pan), imleç odaklı yakınlaştırma (zoom), canlı EN/TR/efekt/yağ/Node ID arama, hızlı kategori çipleri (`Spirit / Mana`, `Elemental`, `Krit / Hasar`, `Can / ES / Zırh`, `Hız / Kaos / Minion`) ve 6 sınıf bölgesine tek tıkla atlama eklendi.",
                "Eşleşen düğümler ağaçta altın parıltıyla vurgulanır; sağdaki Inspector kartında seçili/üzerine gelinen düğümün EN/TR adı, renkli Liquid Emotion yağ rozetleri, tam etkileri, bölge etiketi ve Node ID gösterilir. Çift tıklamayla doğrudan seçilir veya `✦ Herhangi Bir Anoint` seçilebilir.",
            ],
            "en": [
                "Added a **`🌳 Pick on Tree`** button directly inside the Upgrade Finder Anoint bar (between `✦ Any` and `📋 Paste Passive`), plus a compact **`🌳`** picker button on `Allocates #` rows in Live Search Studio (`SharedStatFilterRow`).",
                "Bundled offline PoE 2 1.0 Passive Skill Tree geometry (`passive_tree_map.json`, 213 KB: 4,515 nodes, 5,199 curved PoB2 orbit-arc connectors, **960/960 anointable Notables**, 6 class regions, and Keystone reference metadata) with hot-data cache reload support.",
                "The interactive `PassiveTreePickerDialog` provides smooth drag-pan, cursor-centered wheel zoom, live EN/TR/effect/oil/Node ID search with golden constellation highlights, quick category chips, and 6 one-click class-region jumps.",
                "Hovering or selecting any node updates the right-side Inspector card (EN/TR name, color-coded Liquid Emotion oil badges, full effects, region, and Node ID); double-clicking confirms immediately, and `✦ Any Anoint` is available at the bottom.",
            ],
            "zh": [
                "在升级查找涂油栏（`✦ 任意` 与 `📋 粘贴天赋` 之间）新增 **`🌳 天赋树选择`** 按钮，并在实时监控工作室（`SharedStatFilterRow`）的 `Allocates #` 行新增紧凑型 **`🌳`** 按钮。",
                "内置离线 PoE 2 1.0 天赋树几何数据（`passive_tree_map.json`，213 KB：4,515 个节点、5,199 条 PoB2 弧线连接、**960/960 可涂油核心天赋**、6 大职业起始区域及基石天赋参考信息），并接入热数据重载。",
                "`PassiveTreePickerDialog` 支持平滑拖动平移、以光标为中心的滚轮缩放、EN/TR/效果/蒸馏情绪/节点 ID 实时搜索高亮、快捷分类标签以及 6 个职业区域一键跳转。",
                "悬停或选中任意节点时右侧详情卡实时显示名称、彩色蒸馏情绪徽章、完整效果、区域与节点 ID；双击可直接确认，底部同时提供 `✦ 任意涂油` 快捷选择。",
            ],
        },
        fixes={
            "tr": [
                "Windows DPI ölçeklendirmesinde `Özel Affix / Mod Ara` (`ModeTabBtn`) butonunun seçili durumda son harfinin hafifçe kesilmesini önlemek için sabit `font-weight: 700` ve daha geniş yatay dolgu uygulandı.",
            ],
            "en": [
                "Fixed slight Windows DPI text clipping on the checked `ModeTabBtn` (`Özel Affix / Mod Ara`) by keeping `font-weight: 700` consistent in the base style and slightly increasing horizontal padding.",
            ],
            "zh": [
                "统一 `ModeTabBtn` 基础与选中状态的 `font-weight: 700` 并略微增加水平内边距，修复 Windows DPI 缩放下按钮文字轻微裁切的问题。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.53.0",
        date="2026-12-26",
        title={
            "tr": "Herhangi Bir Anoint ('Allocates #') Arama & Sonuçlarda Pasif Önizlemesi",
            "en": "Any Anoint ('Allocates #') Search & Result Notable Previews",
            "zh": "任意涂油 ('Allocates #') 搜索与结果天赋预览",
        },
        features={
            "tr": [
                "Kolyelerde belirli bir pasif seçmeden **herhangi bir pasif nodu atanmış (anointed)** ilanları tek tıkla aramak için **`✦ Herhangi`** butonu ve `★ Herhangi Bir Anoint (Tümü)` seçeneği eklendi (Trade2'ye temiz `{\"id\": \"enchant.stat_2954116742\"}` varlık filtresi gönderir).",
                "Yükseltme Bul'da `+ Anoint` kutusunu boş bırakarak ekleme veya ana affix listesinden `[ENC] Allocates #` seçme de doğrudan herhangi bir anoint filtresi ekler; sonradan belirli bir Notable seçilirse eski `Herhangi` satırı otomatik olarak değiştirilir.",
                "Canlı Arama Stüdyosu'nda (`SharedStatFilterRow`) `Allocates #` boş bırakıldığında veya `★ Herhangi Bir Anoint (Tümü)` seçildiğinde herhangi bir anoint filtresi oluşturulur ve `Allocates: Herhangi` etiketiyle özetlenir.",
                "Yükseltme Bul sonuç tablosu (öncelikli `✦ Allocates ...`), alt detay çubuğu (pasif adı + ilk etki satırı) ve `ItemPreviewPopup` önizleme kartı (mor `✦ Allocates` başlığı + `↳` etki satırları) artık atanan pasif yeteneği doğrudan gösterir.",
                "Özel arama sonuçlarının `deltas` listesine `Spirit` eklendi.",
            ],
            "en": [
                "Added a one-click **`✦ Any`** button and `★ Any Anoint (Allocates #)` dropdown option to find amulets anointed with **ANY** passive node (emits a clean Trade2 presence filter `{\"id\": \"enchant.stat_2954116742\"}` without an `option` constraint).",
                "Leaving the Anoint input blank and clicking `+ Anoint`, or picking `[ENC] Allocates #` from the main affix picker, adds the Any Anoint filter directly; selecting a specific Notable later automatically replaces the redundant Any Anoint row.",
                "Live Search Studio (`SharedStatFilterRow`) supports blank / `★ Any Anoint` round-tripping and summarizes it as `Allocates: Any`.",
                "Upgrade Finder results now prioritize `✦ Allocates ...` at the front of the mod summary column, show the notable name and first effect line in the bottom detail bar, and render purple `✦ Allocates` headers with `↳` passive effect lines in `ItemPreviewPopup`.",
                "Added `Spirit` to custom search candidate `deltas`.",
            ],
            "zh": [
                "新增一键 **`✦ 任意`** 按钮与 `★ 任意涂油 (Allocates #)` 选项，用于搜索带有**任意**核心天赋涂油的项链（发送无 `option` 限制的 Trade2 存在筛选 `{\"id\": \"enchant.stat_2954116742\"}`）。",
                "涂油框留空点击 `+ 涂油` 或在主词缀列表中选择 `[ENC] Allocates #` 均会直接添加任意涂油筛选；之后再选择具体核心天赋时会自动替换旧的任意涂油行。",
                "实时监控工作室（`SharedStatFilterRow`）现支持留空 / `★ 任意涂油` 往返解析并显示为 `Allocates: 任意`。",
                "升级查找结果列表现优先显示 `✦ Allocates ...`，底部详情栏显示节点名称及首条效果，`ItemPreviewPopup` 预览卡以紫色标题及 `↳` 效果行展示已涂油天赋。",
                "在自定义搜索候选物品的 `deltas` 中新增 `Spirit` 指标。",
            ],
        },
        fixes={},
    ),
    ChangelogEntry(
        version="1.52.0",
        date="2026-12-26",
        title={
            "tr": "Kolye Spirit Arama Düzeltmesi & Pasif Ağaç Anoint (Allocates) Desteği",
            "en": "Amulet Spirit Search Fix & Passive Tree Anoint (Allocates) Support",
            "zh": "项链精魂搜索修复与天赋涂油 (Allocates) 支持",
        },
        features={
            "tr": [
                "Yükseltme Bul (Özel Mod Ara), Canlı Arama Stüdyosu ve Ctrl+D Fiyat Kontrolü'ne tam **Kolye Anoint (`Allocates #` / `enchant.stat_2954116742`)** desteği eklendi (960 çevrimdışı Notable pasif yetenek, EN/TR isim + efekt arama ve sıvı duygu tarifleri dahil).",
                "**`📋 Pasif Yapıştır`** butonu eklendi: Oyun içi Pasif Ağacından Ctrl+C ile kopyaladığınız bir Notable nodunu (EN veya TR), anointed kolyeyi ya da PoB2 `Node ID` metnini tek tıkla kolye filtresine ekleyebilirsiniz.",
                "Kolye ve ekipmanlar için `weighted:spirit_total` (**Toplam Spirit: Explicit + Implicit + Fractured + Desecrated + Enchant**) ağırlıklı araması ve özel **Kolyeler** hızlı çipleri (`+ Top. Ruh (Spirit)`, `+ Top. Zeka (Int)`) eklendi.",
                "Türkçe istemciden kopyalanan anointed kolyeler (`... dağıtır (efsun)`) otomatik olarak `Allocates <Notable>` Trade2 filtresine dönüştürülür ve `ENC` mor rozetiyle gösterilir.",
            ],
            "en": [
                "Added full **Amulet Anoint (`Allocates #` / `enchant.stat_2954116742`)** support across Upgrade Finder (Custom Search), Live Search Studio, and Ctrl+D Price Check — backed by an offline database of 960 Notable passives with EN/TR names, effects, and Liquid Emotion oils.",
                "Added a **`📋 Paste Passive`** button that parses Ctrl+C copies directly from the in-game Passive Skill Tree (EN or TR), anointed amulet tooltips, or PoB2 `Node ID` text into an exact `value.option` Anoint filter.",
                "Added synthetic `weighted:spirit_total` (**Total Spirit across Explicit + Implicit + Fractured + Desecrated + Enchant**) weighted-group querying plus dedicated **Amulets** quick chips (`+ Total Spirit`, `+ Total Intelligence`).",
                "Turkish anointed amulets (`... dağıtır (efsun)`) now normalize directly to `Allocates <Notable>` and display with a distinct purple `ENC` badge without numeric spinboxes.",
            ],
            "zh": [
                "在升级查找（自定义词缀）、实时监控工作室与 Ctrl+D 查价窗口中新增完整的 **项链涂油 (`Allocates #` / `enchant.stat_2954116742`)** 支持，内置 960 个核心天赋离线数据（支持 EN/TR 名称、效果搜索与涂油配方提示）。",
                "新增 **`📋 粘贴天赋`** 按钮，可直接解析游戏内天赋树 Ctrl+C 文本（英文/土耳其文）、已涂油项链或 PoB2 `Node ID`，一键添加精确的 `value.option` 过滤条件。",
                "新增 `weighted:spirit_total`（汇总 Explicit + Implicit + Fractured + Desecrated + Enchant 精魂）加权查询及专属 **项链** 快捷按钮（`+ 总精魂 (Spirit)`、`+ 总智慧 (Int)`）。",
                "土耳其语客户端的涂油词缀（`... dağıtır (efsun)`）现可自动标准化为 `Allocates <Notable>`，并以紫色 `ENC` 徽章显示。",
            ],
        },
        fixes={
            "tr": [
                "Nadir Kolyeler'de `# to Spirit` + `# to Intelligence` aramasının 0 sonuç döndürmesine yol açan stat ID çakışması giderildi (`explicit.stat_2704225257` yerine gerçek ekipman stat ID'si `explicit.stat_3981240776` seçilir). Aynı sınıf-farkındalıklı çakışma çözümü `Wands`, `Staves`, `Foci`, `Sceptres`, `Shields` ve `Belts` (`Charm Slot`) için de uygulandı.",
                "`_VERIFIED_CHIPS['spirit']` ve `['intelligence']` ID'leri düzeltildi (`explicit.stat_3981240776` ve `pseudo.pseudo_total_intelligence`).",
                "Yükseltme Bul'da akıllı çipe tıklandığında oluşan çökme (`_append_custom_filter_row` → `add_custom_filter_row`) giderildi ve bütçe sınırsızken `best_in_budget` / metrik sıralamalarının `price: asc` kullanması sağlandı.",
            ],
            "en": [
                "Fixed the `# to Spirit` stat ID collision that caused Rare Amulet searches to return 0 results (`explicit.stat_2704225257` → equipment Spirit `explicit.stat_3981240776`). Applied the same class-aware tie-breaking to `Wands`, `Staves`, `Foci`, `Sceptres`, `Shields`, and `Belts` (`Charm Slot`).",
                "Corrected `_VERIFIED_CHIPS['spirit']` (`explicit.stat_3981240776`) and `_VERIFIED_CHIPS['intelligence']` (`pseudo.pseudo_total_intelligence`).",
                "Fixed a crash when clicking smart upgrade chips (`_append_custom_filter_row` → `add_custom_filter_row`) and made `best_in_budget`/metric sorts fall back to `price: asc` when budget is unlimited.",
            ],
            "zh": [
                "修复了导致稀有项链 `# to Spirit` + `# to Intelligence` 搜索返回 0 结果的词缀 ID 冲突（`explicit.stat_2704225257` → 装备精魂 `explicit.stat_3981240776`），并为法杖、长杖、法器、权杖、盾牌及腰带（护符槽）应用了相同的按装备类别消歧规则。",
                "修正了 `_VERIFIED_CHIPS['spirit']` 与 `['intelligence']` 对应的 stat ID。",
                "修复了点击智能升级快捷按钮时的崩溃问题，并在无预算上限时将 `best_in_budget` / 指标排序回退为 `price: asc`。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.51.0",
        date="2026-12-26",
        title={
            "tr": "Piyasa Gezgini Eşya Detay Önizlemesi & Canlı Liste İzolasyonu",
            "en": "Market Explorer Item Detail Hover Preview & Stale Listing Guard",
            "zh": "市场浏览器物品详情悬停预览与旧列表隔离",
        },
        features={
            "tr": [
                "Piyasa Gezgini sol alt kartındaki eşya ikonu ve başlığı üzerine gelindiğinde, canlı Trade2 araması yapmadan bile PoE 2 tarzı tam önizleme kartı açılır (Runelar, Omen'ler, Soul Core'lar, Currency, Unique eşyalar, Lineage destek taşları dahil tüm kategoriler).",
                "Önizleme kartları artık `poe2db.tw` üzerinden (dil desteğiyle: TR/EN/CN, 7 günlük disk önbelleği ve **sıfır** GGG Trade2 hız limiti tüketimiyle) eşya özelliklerini, gereksinimleri, bağlı (Bonded) rün bonuslarını, ikincil/kullanım açıklamalarını (`descrText` / `secDescrText`) ve hikâye metnini (`flavourText`) gösterir; açık kart veri geldiğinde canlı olarak güncellenir.",
                "`parse_trade_api_item` ve `ItemPreviewPopup` artık `secDescrText`, `descrText`, `utilityMods` ve `flavourText` alanlarını destekler.",
            ],
            "en": [
                "Hovering the item icon or title in the bottom-left Market Explorer detail card now displays the full PoE 2-style `ItemPreviewPopup` even before triggering a live Trade2 search — covering Runes, Omens, Soul Cores, Currency, Uniques, Lineage Support Gems, and more.",
                "Tooltips progressively enrich from `poe2db.tw` (localized TR/EN/CN with 7-day disk caching and **zero** GGG Trade2 rate-limit usage) including properties, requirements, Bonded rune bonuses, usage/secondary descriptions (`descrText` / `secDescrText`), and `flavourText`, live-updating the open popup on arrival.",
                "`parse_trade_api_item` and `ItemPreviewPopup` now parse and render `secDescrText`, `descrText`, `utilityMods`, and `flavourText`.",
            ],
            "zh": [
                "在市场浏览器左下角详情卡片中，将鼠标悬停在物品图标或标题上即可显示完整的 PoE 2 风格物品预览卡（包括符文、预兆、灵魂核心、通货、暗金、血脉辅助宝石等所有分类），无需提前执行实时 Trade2 搜索。",
                "预览内容通过 `poe2db.tw`（支持 TR/EN/CN 本地化与 7 天磁盘缓存，**零** GGG Trade2 限流消耗）异步加载属性、需求、绑定符文（Bonded）加成、使用说明（`descrText` / `secDescrText`）与风味文本（`flavourText`），并在弹窗打开期间实时刷新。",
                "`parse_trade_api_item` 与 `ItemPreviewPopup` 现已支持解析和显示 `secDescrText`、`descrText`、`utilityMods` 与 `flavourText`。",
            ],
        },
        fixes={
            "tr": [
                "Piyasa Gezgini'nde farklı bir eşyaya geçildiğinde önceki canlı arama sonuçlarının (ör. `Pragmatism` ilanları) yeni seçilen eşyanın (`Emergent Vigour`) önizlemesine karışması engellendi; ayrıca eski sırasız canlı arama yanıtlarının yeni sonuçları ezmesini önleyen istek sırası koruması eklendi.",
            ],
            "en": [
                "Prevented stale live Trade2 listings from a previously searched item (e.g. `Pragmatism`) from leaking into a newly selected item's hover preview (e.g. `Emergent Vigour`), and added a request sequence guard so out-of-order live search responses cannot overwrite newer results.",
            ],
            "zh": [
                "修复了在市场浏览器中切换选中物品时，上一个实时搜索结果（如 `Pragmatism`）混入新物品（如 `Emergent Vigour`）悬停预览的问题，并增加了请求序号保护防止乱序响应覆盖最新结果。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.50.3",
        date="2026-12-25",
        title={
            "tr": "WebSocket TLS/SSL Bağlantı Kopması & Otomatik Yeniden Bağlanma Düzeltmesi",
            "en": "WebSocket TLS/SSL Close & Auto-Reconnect Fix",
            "zh": "修复 WebSocket TLS/SSL 断开误报与自动重连",
        },
        fixes={
            "tr": [
                "`v1.50.2` ile eklenen istemci kaynaklı `ping(b'ka')` zamanlayıcısı kaldırıldı; Qt `QWebSocket` artık tarayıcılarla aynı şekilde yalnızca sunucunun ping karelerine yanıt vererek Windows TLS soketlerinin gereksiz kopmasını önler.",
                "`The TLS/SSL connection has been closed` ve Qt `QAbstractSocket.SocketError` (ör. `RemoteHostClosedError`, `NetworkError`, `SocketTimeoutError`) hataları artık kalıcı `HATA` yerine geçici kopma olarak sınıflandırılıp üstel geri çekilmeyle otomatik yeniden bağlanır; bu sırada Akıllı Yedek Kontrol aktif kalır.",
                "Yeniden bağlanmadan önce takılı kalmış `QWebSocket` durumları `abort()` ile temizlenir; `HTTP 401/403` kimlik hataları yeniden denenmeye devam etmez.",
            ],
            "en": [
                "Removed the unsolicited client-initiated WebSocket `ping(b'ka')` timer added in `v1.50.2` so Qt `QWebSocket` behaves identically to browsers (only responding to server-sent PING frames) and avoids spurious disconnects on Windows TLS sockets.",
                "Classified `The TLS/SSL connection has been closed` and Qt `QAbstractSocket.SocketError` values (such as `RemoteHostClosedError`, `NetworkError`, `SocketTimeoutError`) as transient disconnects with automatic exponential-backoff reconnect while keeping Smart Fallback Poll active.",
                "Called `abort()` on stale non-unconnected `QWebSocket` instances before reopening while keeping `HTTP 401/403` strictly non-retryable.",
            ],
            "zh": [
                "移除了 `v1.50.2` 中新增的客户端主动 WebSocket `ping(b'ka')` 定时器，使 Qt `QWebSocket` 与浏览器行为一致（仅响应服务端 PING），避免 Windows TLS 套接字被异常断开。",
                "将 `The TLS/SSL connection has been closed` 以及 Qt `QAbstractSocket.SocketError`（如 `RemoteHostClosedError`、`NetworkError`、`SocketTimeoutError`）识别为临时断开并自动退避重连，同时保持智能备用轮询继续运行。",
                "在重连前对处于异常状态的 `QWebSocket` 执行 `abort()` 清理，并继续禁止对 `HTTP 401/403` 自动重试。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.50.2",
        date="2026-12-25",
        title={
            "tr": "GGG Trade2 1 Saatlik Hız Limiti (3600 sn) ve Akıllı Yedek Kontrol Düzeltmesi",
            "en": "GGG Trade2 1-Hour Rate Limit (3600s) & Smart Fallback Poll Fix",
            "zh": "GGG Trade2 1 小时限流 (3600秒) 与智能备用轮询修复",
        },
        fixes={
            "tr": [
                "WebSocket bağlantısı sağlıklı ve doğrulanmışken (`WS: doğrulandı ✓`) her 45 saniyede bir tüm takiplere paralel HTTP arama isteği atan yedek yoklama davranışı düzeltildi: Akıllı Yedek Kontrol artık yalnızca WS koptuğunda/yanıt vermediğinde ve sırayla (tek seferde 1 takip, en az 30sn ara / takip başına 90sn) çalışır.",
                "`RateLimiter` artık `X-Rate-Limit-Rules`, `X-Rate-Limit-Account`, `X-Rate-Limit-Client` ve `X-Rate-Limit-Ip` kurallarını birlikte izler; 60sn/300sn/3600sn pencerelerini doğru hesaplar, eşzamanlı istekleri `reserve()` ile korur ve arka plan kontrolleri için %60 kota tavanı uygulayarak etkileşimli aramalarınızı korur.",
                "Aktif WebSocket bağlantıları için RFC 6455 ping/pong keepalive (45sn) eklendi; donan bağlantılar otomatik kapatılıp yeniden bağlanır.",
                "Uzun hız limiti bekleme süreleri artık ham saniye (`3487 sn`) yerine okunabilir biçimde (`58 dk 7 sn` / `1 sa 5 dk`) gösterilir ve bekleme süresince yedek kontroller otomatik duraklatılır.",
            ],
            "en": [
                "Fixed unconditional 45s parallel HTTP fallback polling while WebSocket was already healthy and verified: Smart Fallback Poll now polls only when WS disconnects or stalls, strictly round-robin (1 watch per tick, 30s global gap / 90s per-watch cooldown).",
                "Upgraded `RateLimiter` to track `X-Rate-Limit-Rules` including `Account`, `Client`, and `Ip` headers across long sliding windows (60s/300s/3600s), added in-flight `reserve()` guards, and enforced a 60% background ceiling so polling never starves interactive searches.",
                "Added RFC 6455 WebSocket ping/pong keepalive (45s) to detect silently dropped connections and trigger automatic reconnect + fallback polling.",
                "Formatted long rate-limit wait durations in human-readable form (e.g. `58m 7s` instead of `3487s`) and paused background polling and watcher ticks until cooldown clears.",
            ],
            "zh": [
                "修复了 WebSocket 已正常连接并验证时仍每 45 秒并行发送备用 HTTP 搜索请求的问题：智能备用轮询现仅在 WS 断开或无响应时按轮询方式执行（每次仅 1 个监控，全局间隔 ≥30 秒 / 单个监控 ≥90 秒）。",
                "升级 `RateLimiter`，同时解析 `X-Rate-Limit-Rules` 及 `Account`、`Client`、`Ip` 多窗口限流规则（60秒/300秒/3600秒），新增并发 `reserve()` 保护并为后台请求设置 60% 配额上限。",
                "新增 RFC 6455 WebSocket ping/pong 保活检测（45 秒），及时发现静默断连并触发自动重连与备用轮询。",
                "将较长的限流等待时间格式化为易读格式（如 `58分7秒` 而非 `3487秒`），并在冷却期间自动暂停备用轮询与后台监控。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.50.1",
        date="2026-12-25",
        title={
            "tr": "hot_data\\.manifest.json WinError 5 Açılış Çökmesi Düzeltmesi",
            "en": "hot_data\\.manifest.json WinError 5 Startup Crash Fix",
            "zh": "修复 hot_data\\.manifest.json WinError 5 启动崩溃",
        },
        fixes={
            "tr": [
                "Antivirüs, Windows Defender veya NTFS izin kilidi nedeniyle hot_data\\.manifest.json dosyasında oluşan [WinError 5] Erişim engellendi açılış çökmesi giderildi; uygulama artık kilitli sıcak veri yerine güvenle gömülü veriye düşer.",
                "Python 3.12'de PermissionError fırlatabilen Path.exists()/is_file()/is_dir()/is_symlink() kontrolleri tüm başlangıç yükleyicilerinde (config, kayıtlı canlı aramalar, watcher, ekipman, build profili ve oturum) koruma altına alındı.",
                "Windows'ta sıcak veri güncelleme ve sıfırlama sırasında salt-okunur/gizli dosya öznitelikleri güvenli biçimde temizlenir.",
            ],
            "en": [
                "Fixed the [WinError 5] Access Denied startup crash on hot_data\\.manifest.json caused by antivirus/Windows Defender locks or stale NTFS ACLs; the app now safely falls back to bundled data.",
                "Guarded Path.exists()/is_file()/is_dir()/is_symlink() calls against PermissionError across all startup persistence loaders (config, saved live watches, watcher, equipped gear, build profile, and session snapshot).",
                "Added best-effort clearing of Windows hidden/read-only file attributes during hot-data replacement and reset.",
            ],
            "zh": [
                "修复了因杀毒软件/Windows Defender 锁定或 NTFS 权限异常导致的 hot_data\\.manifest.json [WinError 5] 拒绝访问启动崩溃；现已安全回退到内置数据。",
                "对所有启动配置与状态加载器（设置、已保存实时搜索、监控规则、装备、流派配置与会话快照）的 Path.exists()/is_file()/is_dir()/is_symlink() 调用增加 PermissionError 防护。",
                "在热数据替换与重置时增加尽力清除 Windows 隐藏/只读属性的处理。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.50.0",
        date="2026-12-24",
        title={
            "tr": "Kalıcı Canlı Arama Kayıtları (Kapatma & Güncelleme Sonrası Koruma)",
            "en": "Persistent Saved Live Searches (Survives Restarts & Updates)",
            "zh": "持久化保存实时搜索（重启与更新后保留）",
        },
        features={
            "tr": [
                "Canlı Arama penceresine eklediğiniz tüm takipler (filtreler, etiket, aralık dışı gizleme ve daraltma durumu) atomik olarak %APPDATA%\\PoE2ExaltOverlay\\live_watches.json dosyasına kaydedilir; POESESSID veya geçici ilanlar kaydedilmez.",
                "Uygulama yeniden başlatıldığında veya güncelleme aldığında kayıtlı aramalarınız otomatik olarak durdurulmuş/pasif halde listeye yüklenir; istediklerinizi ▶ butonuyla veya üstteki Başlat ile kendiniz başlatabilirsiniz.",
                "Kayıtlı bir arama ▶ ile başlatıldığında sunucudan taze bir WebSocket query_id otomatik oluşturulur ve bağlantı doğrudan açılır; kart kapatıldığında veya silindiğinde kayıtlı liste güncellenir.",
                "Kayıtlı aramalar varken Canlı Arama penceresi açıldığında filtre paneli listeyi kapatmayacak şekilde kompakt başlar.",
            ],
            "en": [
                "All Live Search watches (filters, label, hide-outside-range flag, and expanded state) are atomically saved to %APPDATA%\\PoE2ExaltOverlay\\live_watches.json — never storing POESESSID or transient listings.",
                "After restarts or app updates, saved watches are restored in a paused state so you can choose which ones to start with ▶ or the top Start button.",
                "Starting a restored watch with ▶ automatically registers a fresh server query_id for WebSocket before connecting; editing, collapsing, or removing a watch updates the saved list immediately.",
                "When saved watches are present, opening Live Search keeps the filter panel collapsed so your restored watch cards are immediately visible.",
            ],
            "zh": [
                "所有实时搜索监控（筛选条件、标签、隐藏超范围选项与展开状态）均会原子保存至 %APPDATA%\\PoE2ExaltOverlay\\live_watches.json，不会保存 POESESSID 或临时商品。",
                "应用重启或更新后，已保存的监控会以暂停状态自动恢复，可随时点击 ▶ 或顶部启动按钮手动开启。",
                "点击 ▶ 启动已恢复的监控时，会自动向服务器注册新的 WebSocket query_id 再建立连接；编辑、折叠或删除监控会实时同步保存列表。",
                "存在已保存的监控时，打开实时搜索窗口默认收起筛选面板，方便直接查看恢复的监控卡片。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.49.2",
        date="2026-12-24",
        title={
            "tr": "PoE 2 1.0 Trade Link Düzeltmesi & Anlık Arama Penceresi Küçültme/Büyütme",
            "en": "PoE 2 1.0 Trade URL Fix & Minimizable Live Search Window",
            "zh": "PoE 2 1.0 交易链接修复与实时搜索窗口最小化/最大化",
        },
        fixes={
            "tr": [
                "Trade ↗ bağlantıları PoE 2 1.0'ın yok saydığı eski ?q= parametresi yerine gzip + base64url (H4sI...) yol formatında üretilir; tarayıcıda boş sayfa yerine filtreli ve satıcıya özel arama doğrudan açılır.",
                "Sorgu gövdesi bulunamadığında pathofexile2.com bağlantısına eklenen desteklenmeyen ?account= eki kaldırıldı.",
                "Canlı Arama penceresi başlık çubuğuna Küçültme (—) ve Büyütme (□) butonları eklendi; 'Üstte Tut' kapalıyken pencere artık zorla en üstte sabitlenmez.",
                "H4sI... biçimli bağlantılardan Canlı Arama açıldığında sorgu otomatik çözülüp sunucudan gerçek WebSocket query_id alınır; pencere küçültüldüğünde canlı takipler kapanmaz ve bildirimler doğru tetiklenir.",
            ],
            "en": [
                "Trade ↗ links now encode queries as PoE 2 1.0 gzip + base64url (H4sI...) path slugs instead of the ignored legacy ?q= parameter, so the browser opens with filters and seller intact.",
                "Removed the unsupported ?account= suffix from pathofexile2.com fallback seller URLs when query_payload is unavailable.",
                "Added Minimize and Maximize buttons to the Live Search window title bar and respected the 'Keep on Top' toggle instead of forcing Win32 topmost state.",
                "Opening a H4sI... trade link in Live Search now decodes the query and registers a real server query_id for WebSocket; minimizing keeps watches running and preserves unread alert notifications.",
            ],
            "zh": [
                "Trade ↗ 链接现已使用 PoE 2 1.0 的 gzip + base64url（H4sI...）路径编码，替代会被忽略的旧版 ?q= 参数，打开浏览器后可正确加载筛选条件与卖家过滤。",
                "移除了缺少 query_payload 时附加在 pathofexile2.com 备用卖家链接上的无效 ?account= 参数。",
                "实时搜索窗口标题栏新增最小化与最大化按钮，且仅在勾选“置顶”时才强制窗口置顶。",
                "从 H4sI... 链接打开实时搜索时会自动解码查询并向服务器注册真实 WebSocket query_id；最小化窗口不会中断监控且未读提醒正常触发。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.49.1",
        date="2026-12-24",
        title={
            "tr": "Canlı Arama WebSocket 504/5xx Otomatik Yeniden Bağlanma & Anlaşılır Hata Mesajları",
            "en": "Live Search WebSocket 504/5xx Auto-Reconnect & Friendly Error Messages",
            "zh": "实时搜索 WebSocket 504/5xx 自动重连与友好错误提示",
        },
        fixes={
            "tr": [
                "Canlı Arama WebSocket el sıkışmasında alınan ham Qt hatası (örn. QWebSocketPrivate HTTP 504 Gateway Timeout) yerine anlaşılır TR/EN/ZH uyarı mesajı gösterilir.",
                "Geçici sunucu/ağ hatalarında (HTTP 408/5xx, 504, timeout, bağlantı kopması) üstel geri çekilmeyle otomatik yeniden bağlanma (5sn → 10sn → 20sn → 30sn → 60sn) ve HTTP 429 için özel bekleme (15sn → 30sn → 60sn) eklendi; bu sırada Yedek Kontrol çalışmaya devam eder.",
                "HTTP 401/403 yetkilendirme hatalarında sonsuz yeniden deneme yapılmaz; kullanıcı ayarlara yönlendirilir.",
                "WebSocket HTTP 503 hataları artık üst bardaki sunucu bakımı uyarı sistemine otomatik bildirilir.",
            ],
            "en": [
                "Replaced raw Qt handshake errors (e.g. QWebSocketPrivate HTTP 504 Gateway Timeout) in Live Search with clear localized warning messages.",
                "Added exponential-backoff auto-reconnect for transient server/network errors (5s → 10s → 20s → 30s → 60s) and rate-limit backoff for HTTP 429 (15s → 30s → 60s) while keeping fallback HTTP polling active.",
                "Auth errors (HTTP 401/403) do not retry automatically and continue guiding users to update POESESSID.",
                "WebSocket HTTP 503 responses now feed into the top-bar server maintenance alert banner.",
            ],
            "zh": [
                "将实时搜索中原始的 Qt 握手报错（如 QWebSocketPrivate HTTP 504 Gateway Timeout）替换为清晰的本地化提示信息。",
                "针对临时服务器/网络错误（HTTP 408/5xx、504、超时、断线）新增指数退避自动重连（5s → 10s → 20s → 30s → 60s），并对 HTTP 429 使用专属退避（15s → 30s → 60s），期间备用轮询保持运行。",
                "HTTP 401/403 认证错误不会无限重试，继续引导用户检查 POESESSID。",
                "WebSocket HTTP 503 错误现已自动联动顶部栏服务器维护提醒横幅。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.49.0",
        date="2026-12-23",
        title={
            "tr": "PoE 2 Kayan Haberler, Sunucu Bakım Uyarıları & 3sn Sesli/Yanıp Sönen Canlı Bildirimler",
            "en": "PoE 2 News Ticker, Maintenance Alerts & 3s Audio/Flashing Live Drop Alerts",
            "zh": "PoE 2 滚动新闻条、服务器维护提醒与 3 秒声音/闪烁实时提示",
        },
        features={
            "tr": [
                "Üst barda pürüzsüz kayan PoE 2 haber, yama notu ve hotfix şeridi eklendi (Steam Resmi Duyurular + GGG Tracker RSS + PoE2DB yedek, fareyle üzerine gelince duraklatma ve tıklayarak tarayıcıda açma).",
                "GGG tarzı acil sunucu bakımı ve yeniden başlatma uyarı bandı eklendi; haber akışı, Client.txt sistem mesajları ve Trade/API HTTP 503 durumları otomatik yakalanır ve Oyun İçi Dock'ta kompakt bakım rozeti görünür.",
                "Ayarlar sekmesine kayan haber şeridini ve sunucu bakım uyarılarını ayrı ayrı açıp kapatma seçenekleri eklendi.",
                "Canlı aramada yeni bir eşya düştüğünde 3 saniye boyunca duyulabilir armonik sesli uyarı çalar (harici bağımlılık yok, pencereyi açınca/kapatınca/Hideout'a basınca anında susar).",
                "Yeni canlı düşüşler kullanıcı pencereyi açıp okuyana kadar Oyun İçi Dock (açık/daraltılmış), Ana Panel başlığı, Canlı Piyasa butonu ve Canlı Arama penceresinde yanıp sönen ve kalıcı kehribar uyarı renginde görünür; arka plandayken Windows görev çubuğu da yanıp söner.",
            ],
            "en": [
                "Added a smooth-scrolling PoE 2 news, patch notes, and hotfix marquee ticker in the top bar (Steam Official Announcements + GGG Tracker RSS + PoE2DB fallback, hover-to-pause, click to open in browser).",
                "Added a GGG-style urgent server maintenance/restart alert banner fed by news feeds, Client.txt system-channel notices, and Trade/API HTTP 503 detection, plus a compact maintenance chip on the In-Game Dock.",
                "Added independent Settings toggles for the scrolling news ticker and server maintenance alerts.",
                "Live Search drops now play a zero-dependency 3.0-second harmonic audio alert (immediately cancelled when opening Live Search, muting, clicking Hideout, or closing).",
                "Unread live drops flash every 420 ms and stay highlighted in persistent amber warning color across the In-Game Dock (expanded & collapsed), Dashboard header, Market Live button, and Live Search window until opened/acknowledged, plus Windows taskbar flashing.",
            ],
            "zh": [
                "顶部栏新增平滑滚动的 PoE 2 新闻、补丁说明与热修复快讯条（Steam 官方公告 + GGG Tracker RSS + PoE2DB 备用源，悬停暂停、点击在浏览器中打开）。",
                "新增 GGG 风格的紧急服务器维护/重启警示横幅，支持从新闻源、Client.txt 系统频道通知及 HTTP 503 自动检测，并在游戏内悬浮条显示紧凑维护徽章。",
                "设置页面新增滚动新闻条与服务器维护提醒的独立开关。",
                "实时搜索有新物品上架时播放 3.0 秒和弦提示音（无外部依赖，打开实时搜索、静音、点击藏身处或关闭时立即停止）。",
                "未读实时新挂单会在游戏内悬浮条（展开与折叠状态）、主面板标题、实时市场按钮及实时搜索窗口中每 420 毫秒闪烁并保持琥珀警示色，直至用户打开/已读；后台时还会闪烁 Windows 任务栏。",
            ],
        },
        fixes={
            "tr": [
                "Oyun içi sohbet/fısıltı mesajlarının sahte sunucu bakımı uyarısı tetiklemesi engellendi; yalnızca resmi sistem kanalı satırları işlenir.",
                "RSS ayrıştırıcı XML varlık (<!ENTITY) saldırılarına karşı korumalı ve PoE 1 başlıklarını filtreleyecek şekilde sertleştirildi.",
            ],
            "en": [
                "Hardened Client.txt maintenance parsing to match system-channel lines only after whisper/death/level-up checks so player whispers cannot spoof notices.",
                "Hardened RSS parsing against XML entity expansion and filtered out PoE 1 threads.",
            ],
            "zh": [
                "强化 Client.txt 维护消息解析，仅在私聊/死亡/升级匹配之后匹配系统频道行，防止玩家私聊伪造维护公告。",
                "强化 RSS 解析以防范 XML 实体展开，并过滤掉 PoE 1 帖子。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.48.0",
        date="2026-12-23",
        title={
            "tr": "Canlı Arama İlan Süre Kontrolü, Pasif Gösterim ve Listeden Kaldırma",
            "en": "Live Search Listing Expiry Check, Passive Display & Removal",
            "zh": "实时搜索挂单过期检查、失效显示与列表移除",
        },
        features={
            "tr": [
                "Otomatik ve tek tıkla ('⏱ Süre Kontrol' / ↻) ilan geçerlilik kontrolü eklendi: arama yoklaması uzlaştırması ve /api/trade/fetch doğrulamasıyla süresi dolan veya satılan ilanlar tespit edilir, aktif ilanların Hideout jetonları otomatik tazelenir.",
                "Hideout'a gitmeye çalışırken jetonu dolmuş ('token_expired') ilanlar anında pasif olarak işaretlenir.",
                "Süresi dolan veya satılan ilanlar '[SÜRESİ DOLDU]' / '[SATILDI]' etiketi, üstü çizili soluk görünüm ve devre dışı Hideout butonuyla pasif gösterilir; Hızlı Satın Alma çubuğundan ve Oyun İçi Dock'tan otomatik düşürülür.",
                "Her satıra tek tıkla kaldırma ('×') butonu ve takip kartı/alt çubuğa toplu 'Pasifleri Kaldır (N)' / 'Pasifleri Temizle (N)' butonları eklendi; kaldırılan ilanlar sonraki yoklamalarda tekrar listeye gelmez.",
            ],
            "en": [
                "Added automatic and 1-click ('⏱ Check Expiry' / ↻) listing availability verification via poll reconciliation and /api/trade/fetch, plus automatic hideout token refresh for active listings.",
                "Clicking Hideout on a listing whose token has expired ('token_expired') now immediately marks it passive across Live Search, Quick-Snipe bar, and In-Game Dock.",
                "Expired/sold listings are displayed as passive with '[EXPIRED]' / '[SOLD]' tags, dimmed strikethrough styling, and a disabled Hideout button.",
                "Added per-row remove ('×') buttons and bulk 'Remove Expired (N)' / 'Clear Expired (N)' controls; dismissed listings will not reappear on subsequent polls.",
            ],
            "zh": [
                "新增自动与一键（“⏱ 检查过期” / ↻）挂单有效性检查（结合轮询对账与 /api/trade/fetch 校验），并自动刷新有效挂单的藏身处令牌。",
                "点击藏身处遇到令牌过期（token_expired）时，会立即在实时搜索、快捷抢购栏与游戏内悬浮条中将该挂单标记为失效。",
                "已过期或已售出的挂单会显示 “[已过期]” / “[已售]” 标签、灰色删除线样式及禁用的藏身处按钮。",
                "每行新增单条移除（“×”）按钮，并在监控卡片与底栏新增批量“清除过期 (N)”/“清理过期 (N)”按钮；已移除挂单不会在后续轮询中重复出现。",
            ],
        },
        fixes={
            "tr": [
                "Eski query_id süresi dolduğunda süre kontrolü '?query=' olmadan bir kez daha denenir; HTTP 429/bağlantı hatalarında aktif ilanlar yanlışlıkla pasif yapılmaz.",
            ],
            "en": [
                "Expiry checks retry once without '?query=' when a query ID has expired, and never falsely mark listings passive on HTTP 429 or network errors.",
            ],
            "zh": [
                "当 query_id 过期时，有效性检查会去掉 '?query=' 参数自动重试一次，且在 HTTP 429 或网络错误时不会误标失效。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.47.0",
        date="2026-12-22",
        title={
            "tr": "Canlı Arama Min–Maks Fiyat Aralığı, Otomatik Tamamlama & Yerleşim Düzeltmesi",
            "en": "Live Search Min–Max Price Range, Autocomplete & Layout Fix",
            "zh": "实时搜索最低–最高价格区间、自动补全与布局修复",
        },
        features={
            "tr": [
                "Uygulama İçi Anlık Arama penceresine oyun içi marketteki gibi Min (Taban) – Maks (Tavan) Fiyat aralığı ve para birimi seçimi eklendi.",
                "'Aralık dışını gizle' seçeneği artık hem alt hem üst fiyat sınırına göre gelen ilanları filtreliyor.",
            ],
            "en": [
                "Added Min–Max Buyout Price range inputs and currency selector to the in-app Live Search window, matching the in-game PoE2 market UI.",
                "'Hide outside range' now filters incoming listings against both the lower and upper price bounds.",
            ],
            "zh": [
                "应用内实时搜索窗口新增最低–最高一口价区间输入与货币选择，与游戏内 PoE2 市场界面保持一致。",
                "“隐藏超范围”现已同时依据价格下限和上限过滤新挂单。",
            ],
        },
        fixes={
            "tr": [
                "Otomatik tamamlamadan eşya seçildiğinde '[Base · ...]' / '[Unique · ...]' etiketinin arama kutusuna yapışıp sahte yazım hatası üretmesi ve sorguyu bozması düzeltildi (_ItemNameCompleter.pathFromIndex + strip_suggestion_suffix).",
                "Dar pencerelerde (örn. ~920px) Fiyat kutusunun Nadirlik açılır listesiyle ve onay kutularıyla çakışması 3 satırlı temiz yerleşimle giderildi.",
            ],
            "en": [
                "Fixed QCompleter leaking '[Base · ...]' / '[Unique · ...]' display labels into the search box and triggering false typo warnings (_ItemNameCompleter.pathFromIndex + strip_suggestion_suffix).",
                "Reflowed the Live Search filter studio into 3 clean rows so Price inputs no longer overlap the Rarity dropdown or checkboxes on ~920px windows.",
            ],
            "zh": [
                "修复自动补全选中物品后将 '[Base · ...]' / '[Unique · ...]' 标签写入搜索框并误报拼写错误的问题。",
                "将实时搜索筛选工作台重排为 3 行整洁布局，避免约 920px 宽窗口下价格框与稀有度下拉框或复选框重叠。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.46.0",
        date="2026-12-22",
        title={
            "tr": "Unique Eşya Stat/Roll Taban–Tavan Filtreleri & Varyant Rozeti",
            "en": "Unique Item Stat/Roll Range Filters & Variant Badge",
            "zh": "暗金物品词缀数值上下限筛选与变体徽章",
        },
        features={
            "tr": [
                "Piyasa Gezgini canlı satış listesine satır içi 'Stat / Roll Filtreleri' çubuğu eklendi: Unique eşyaların Trade2 doğrulamalı temel/değişken modları ve ilanlarda gözlemlenen aralıkları otomatik listelenir.",
                "Her Unique mod için Taban (Min) / Tavan (Max) aralığı (Türkçe virgül desteği dahil), 3 durumlu Corrupted seçici ve Minimum Soket filtresi girilip tek tıkla yeniden aranabilir.",
                "Girilen tüm stat aralıkları, Corrupted ve soket filtreleri '⚡ Anlık' butonuyla doğrudan Canlı Takip (Live Search) penceresine aktarılır.",
                "Canlı Satış Listesi başlığına aranan tam eşya/taban varyant rozeti (örn. Agnar · Runemastered Vampiric Longsword) eklendi.",
            ],
            "en": [
                "Added an inline 'Stat / Roll Filters' bar in Market Explorer live listings that automatically extracts verified Trade2 mods and observed min–max ranges for any Unique item.",
                "Filter Unique listings directly by Min/Max roll bounds, 3-state Corrupted toggle, and Minimum Sockets, then re-query Trade2 in one click.",
                "All active stat ranges, Corrupted state, and socket filters carry over automatically when clicking '⚡ Live' to open Live Search.",
                "Added an exact item/base variant badge (e.g. Agnar · Runemastered Vampiric Longsword) to the Live Listings header.",
            ],
            "zh": [
                "市场浏览器实时挂单新增内联“词缀 / 数值筛选”栏，自动提取任意暗金物品已验证的 Trade2 词缀及当前挂单观测范围。",
                "支持直接为暗金词缀设置下限/上限数值、三态 Corrupted 腐化筛选与最少插槽数，一键重新查询 Trade2。",
                "点击“⚡ 实时”时，所有已填词缀范围、腐化状态和插槽筛选会自动带入实时盯盘窗口。",
                "实时挂单标题新增精确物品/底材变体徽章（如 Agnar · Runemastered Vampiric Longsword）。",
            ],
        },
        fixes={
            "tr": [
                "Agnar akıllı çipleri artık yanlış rare '#% increased' ID'leri yerine gerçek Unique '+#% to Critical Hit Chance', '+#% to Critical Damage Bonus' ve 'Leeches #% of Physical Damage as Life' Trade2 ID'lerini kullanıyor.",
            ],
            "en": [
                "Fixed Agnar smart preset chips to use the real Unique Trade2 stat IDs ('+#% to Critical Hit Chance', '+#% to Critical Damage Bonus', 'Leeches #% of Physical Damage as Life') instead of generic rare weapon IDs.",
            ],
            "zh": [
                "修复 Agnar 智能预设标签使用通用稀有武器 ID 的问题，现已改用真实的暗金 Trade2 词缀 ID（基础暴击率、暴击伤害加成、物理偷取生命）。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.45.0",
        date="2026-12-22",
        title={
            "tr": "Önizleme Kartı Konumlandırma & Tıklama Geçirgenliği",
            "en": "Item Preview Popup Placement & Click-Through",
            "zh": "物品预览弹窗定位与鼠标穿透修复",
        },
        fixes={
            "tr": [
                "Piyasa Gezgini canlı satış listesinde eşya önizleme kartının Trade / Hideout / Fısıltı butonlarının üzerine binmesi düzeltildi; kart artık tablonun solunda açılıyor.",
                "İşlem sütunu ve satır aksiyon butonları üzerine gelindiğinde önizleme kartı otomatik gizleniyor (Piyasa Gezgini ve Yükseltme Bul).",
                "ItemPreviewPopup penceresine Windows OS düzeyinde tıklama geçirgenliği (WindowTransparentForInput) eklendi.",
                "Uzun eşya önizleme kartlarının ekran alt kenarından taşmaması için konum sınırlaması iyileştirildi.",
            ],
            "en": [
                "Fixed the Market Explorer live listings item preview popup covering the Trade / Hideout / Whisper buttons; it now anchors cleanly to the left of the table.",
                "Automatically hides item preview popups when hovering the action column or row buttons in Market Explorer and Upgrade Finder.",
                "Added OS-level click-through (WindowTransparentForInput) to ItemPreviewPopup on Windows.",
                "Improved vertical clamping so tall item preview popups no longer clip past the bottom of the screen.",
            ],
            "zh": [
                "修复市场浏览器实时列表中物品预览弹窗遮挡 Trade / Hideout / 密语 按钮的问题，现改为在表格左侧显示。",
                "悬停在市场浏览器与升级查找的操作列或行按钮上时，自动隐藏物品预览弹窗。",
                "为 Windows 上的 ItemPreviewPopup 添加系统级鼠标穿透 (WindowTransparentForInput)。",
                "优化垂直边界裁剪，避免较高的物品预览弹窗超出屏幕底部。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.44.2",
        date="2026-12-22",
        title={
            "tr": "Şişe ve Charm Hızlı Çip Düzeltmesi",
            "en": "Flask & Charm Smart Chip Fix",
            "zh": "药剂与护符快捷标签修复",
        },
        fixes={
            "tr": [
                "Flask ve Charm slotlarında geçersiz soket/zırh/hareket hızı hızlı çipleri kaldırıldı.",
            ],
            "en": [
                "Omitted inapplicable socket/armour/movement smart chips for Flasks and Charms.",
            ],
            "zh": [
                "移除了药剂与护符上不适用的插槽/护甲/移速快捷标签。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.44.1",
        date="2026-12-22",
        title={
            "tr": "Ortak Akıllı Arama Stüdyosu — Hata Düzeltmesi (DashboardWindow)",
            "en": "Unified Smart Search Studio — DashboardWindow Hotfix",
            "zh": "统一智能搜索工作台 — DashboardWindow 修复",
        },
        fixes={
            "tr": [
                "DashboardWindow dosya sonundaki sözdizimi hatası ve Yükseltme Bul hızlı çip nadirlik/isim değişken tanımı düzeltildi.",
                "Windows CI üzerinde test_smart_search_v144.py önizleme dizini için güvenli tmp_path yedeği eklendi.",
            ],
            "en": [
                "Fixed trailing syntax error in DashboardWindow and undefined rarity/unique_name lookup in Upgrade Finder quick chips.",
                "Added safe tmp_path fallback for Windows CI in test_smart_search_v144.py.",
            ],
            "zh": [
                "修复 DashboardWindow 末尾语法错误及升级查找快捷标签中缺失的 rarity/unique_name 变量定义。",
                "为 Windows CI 上的 test_smart_search_v144.py 增加安全的 tmp_path 回退。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.44.0",
        date="2026-12-22",
        title={
            "tr": "Ortak Akıllı Arama Stüdyosu: Yazım Hatası Koruması, Vaal/Unique/Magic Çipleri ve Görünür −/+ Butonları",
            "en": "Unified Smart Search Studio: Typo Guard, Vaal/Unique/Magic Chips & Crisp −/+ Steppers",
            "zh": "统一智能搜索工作台：拼写纠错、瓦尔/暗金/魔法快捷词缀与清晰 −/+ 按钮",
        },
        features={
            "tr": [
                "Ortak Arama & Stat Stüdyosu (smart_search_presets.py, ui/search_studio.py): Canlı Market ve Yükseltme Bul aynı akıllı stat/çip motorunu ve ortak stat satırı bileşenini kullanır (daha az tekrar eden kod, tek tutarlı arayüz).",
                "Bulanık Eşya Adı Tamamlama & Yazım Hatası Koruması: 525 Unique + 2.516 taban eşya destekli otomatik tamamlama; ör. 'agnor' yazıldığında sessizce boş arama açmak yerine 'Bunu mu demek istediniz: Agnar (Vampiric Longsword)?' uyarısı ve tek tık 'Seç ve Ara' butonu çıkar.",
                "Nadirliğe Göre Akıllı Vaal / Unique / Magic / Rare Çipleri: Unique'lerde 'Vaal / Corrupted', 'Temiz (Vaal Adayı)', '2+ Soket', 'Kalite ≥20%', 'Vaal Enchant' ve bilinen imza roll kısayolları; Magic'te 'iLvl ≥81', 'Açık Prefix/Suffix' ve sınıfın en değerli craft modları; Rare'de en çok aranan endgame meta modları tek tıkla eklenir (tamamı core_stats.json'da doğrulanmış gerçek ID'ler).",
                "3 Durumlu Vaal/Corrupted Anahtarı & Canlı Sorgu Önizlemesi: 'Corrupt: Tümü' / 'Corrupted (Vaal)' / 'Temiz (Vaal Adayı)' anahtarı ve Trade2'ye gönderilecek gerçek sorguyu tek satırda gösteren önizleme şeridi eklendi.",
            ],
            "en": [
                "Unified Search & Stat Studio (smart_search_presets.py, ui/search_studio.py): Live Search and Upgrade Finder share one verified stat/preset engine and unified stat-row widget.",
                "Fuzzy Item Autocomplete & Typo Guard: Covers 525 Uniques + 2,516 base items; typing 'agnor' now warns 'Did you mean: Agnar (Vampiric Longsword)?' with a 1-click 'Pick & Search' button instead of silently watching a nonexistent item.",
                "Rarity-Aware Vaal / Unique / Magic / Rare Chips: Unique mode prioritizes Corrupted/Clean Vaal hunt, 2+ Sockets, Quality ≥20%, Enchant hits, and signature unique rolls; Magic mode adds iLvl ≥81, Open Prefix/Suffix, and top craft mods; Rare mode offers endgame meta mods.",
                "3-State Vaal/Corrupted Toggle & Live Query Preview: Clearly shows the exact Trade2 query before starting.",
            ],
            "zh": [
                "统一搜索与词缀工作台（smart_search_presets.py、ui/search_studio.py）：实时市集与升级查找共用同一套词缀行与预设引擎。",
                "模糊补全与拼写纠错：覆盖 525 暗金 + 2,516 底材；输入“agnor”时不再静默空搜，而是提示“您是不是要找：Agnar (Vampiric Longsword)?”并提供一键选择并搜索。",
                "按稀有度智能快捷标签（瓦尔/暗金/魔法/稀有）：暗金侧重腐化/未腐化、2+ 插槽、品质 ≥20%、瓦尔附魔及热门暗金核心词缀；魔法侧重物等 ≥81 与空前后缀；稀有提供热门终局词缀。",
                "3 态腐化切换与实时查询预览：启动前清晰展示将发送到 Trade2 的真实条件。",
            ],
        },
        fixes={
            "tr": [
                "Görünmez Siyah ± Okları Düzeltildi (live_search_window.py, watcher_tab.py): Tüm ham QSpinBox/QDoubleSpinBox kontrolleri altın renkli net '− / +' butonlu DarkSpinBox/DarkDoubleSpinBox ile değiştirildi; 'Min/Maks' alanlarında '+' tıklandığında -99994 yerine doğrudan 0'dan başlar.",
                "Yükseltme Bul Özel Stat Listesi Genişletildi (dashboard_window.py): Silah/zırh için APS, Crit %, Block %, Spirit ve Ward eklendi; üst header butonlarına açıklayıcı ipuçları (tooltip) eklendi.",
            ],
            "en": [
                "Fixed Invisible Black Spinbox Arrows (live_search_window.py, watcher_tab.py): Replaced all raw QSpinBox/QDoubleSpinBox widgets with crisp gold −/+ DarkSpinBox/DarkDoubleSpinBox; clicking '+' on empty Min/Max jumps cleanly to 0.",
                "Expanded Upgrade Finder Special Stats (dashboard_window.py): Added APS, Crit %, Block %, Spirit, and Ward; added clear tooltips to Live Search header controls.",
            ],
            "zh": [
                "修复不可见的黑色数字框箭头（live_search_window.py、watcher_tab.py）：全部替换为金色清晰 −/+ 按钮的 DarkSpinBox/DarkDoubleSpinBox；空值点“+”直接从 0 开始。",
                "扩展升级查找特殊属性（dashboard_window.py）：新增 APS、Crit %、Block %、Spirit、Ward，并为实时搜索顶部按钮补充清晰提示。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.43.0",
        date="2026-12-22",
        title={
            "tr": "Kapsamlı Arama & Kategori Denetimi: Lineage Gem, 7 Günlük Grafik ve 20+ Arama Düzeltmesi",
            "en": "Full Search & Category Audit: Lineage Gems, 7-Day Chart & 20+ Search Fixes",
            "zh": "全面搜索与分类审查：血裔辅助宝石、7天价格图与 20+ 项修复",
        },
        features={
            "tr": [
                "Canlı Market Filtre Stüdyosu Tüm Kategorileri Destekliyor: Eksik 18 Trade2 kategorisi (Skill/Support/Spirit Gems, Uncut Gems, Life/Mana Flasks, Bucklers, Talismans, Traps, Maps, Pinnacle Keys, Sanctum Relics vb.) eklendi; 49/49 kategori artık kayıpsız geri yükleniyor.",
                "Precursor Tablet Nadirlik Ayrımı: [Normal] / [Magic] / [Rare] varyantları artık Piyasa Gezgini'nde ayrı gösteriliyor ve canlı aramada doğru nadirlik filtresiyle sorgulanıyor.",
                "7 Ek Para Birimi Desteği: Canlı Market Filtre Stüdyosu'na Chance, Alchemy, Regal ve Vaal Orb eklendi; '5 chance' artık yanlışlıkla '5 exalted' olmuyor.",
            ],
            "en": [
                "Live Search Filter Studio Covers All 49/49 Trade2 Categories: Added 18 missing categories (Skill/Support/Spirit Gems, Uncut Gems, Life/Mana Flasks, Bucklers, Talismans, Traps, Maps, Pinnacle Keys, Sanctum Relics, etc.) with collision-free round-trip mapping.",
                "Precursor Tablet Variant Support: Displays [Normal] / [Magic] / [Rare] variants distinctly in Market Explorer and forwards rarity in live Trade2 queries.",
                "Expanded Live Search Price Currencies: Added Chance, Alchemy, Regal, and Vaal Orb so '5 chance' is never rewritten to '5 exalted'.",
            ],
            "zh": [
                "实时市集筛选器覆盖全部 49/49 Trade2 分类：补齐 18 个缺失分类（技能/辅助/精魂宝石、未切割宝石、生命/魔力药剂、轻盾、护符、陷阱、地图、巅峰钥匙、圣域遗物等），无冲突往返映射。",
                "先驱石碑变体区分：市集浏览器清晰展示 [Normal] / [Magic] / [Rare]，实时查询时自动附带对应稀有度。",
                "扩展实时搜索计价通货：新增 Chance、Alchemy、Regal、Vaal Orb，避免“5 chance”被错误改为“5 exalted”。",
            ],
        },
        fixes={
            "tr": [
                "Lineage Gem'ler ve Diğer 8 Kategori Artık Boş Dönmüyor (economy_client.py, dashboard_window.py): 'Tüm Kategoriler' işaretsiz olsa bile açılır menüden seçilen non-core 9 kategori (LineageSupportGems [86], UncutGems [42], Expedition, Idols, Verisium, Forgemarks, UniqueSanctumRelics, UniqueTablets, PrecursorTablets) otomatik yükleniyor.",
                "7 Günlük Fiyat Grafiği 10× Ölçek Hatası Düzeltildi (sparkline.py): Tüm değerleri pozitif yüzde serisi dönen 195 eşyada (ör. Chaos Orb 2.89 Ex → 9.88 Ex) grafik artık doğru ölçekleniyor.",
                "Eski Seçili Satır ve Async Çakışma Hataları Düzeltildi (dashboard_window.py, app.py): Enter / ⚡ Anlık artık eski seçili eşya yerine yazılan aramayı çalıştırıyor; yenileme aktif filtreyi silmiyor; yarış koşulu (seq guard) ve UI donması giderildi.",
                "Hayalet Arbitraj & Lineage Gem İpucu: Çekirdek kur yuvarlama farkından doğan sahte +%0.99 kâr giderildi; Lineage Gem boş Trade2 sonucunda Alva Döviz Borsası ipucu gösteriliyor.",
                "Çekirdek Trade2 Arama Düzeltmeleri (stat_matcher.py, item_parser.py, shop_tracker.py, pricer.py, trade_client.py, overlay_window.py): Quarterstaves→Warstaff eşleşmesi, Unique bölme + normal/magic nadirlik çakışması, Superior/Exceptional beyaz taban, TrapTool, Uncut Gem seviyesi, önekli Magic taban, çift dirençli pseudo sayımı, tanımlanmamış Unique Dükkan araması, rollenmiş Waystone/Tablet fiyatlandırması, HTTP 400/403/429 ayrıntılı hata mesajları ve %2F lig kodlaması düzeltildi.",
                "Watcher & Live Studio & Upgrade Finder: Watcher örnek kuralındaki geçersiz Trade2 payload'u (HTTP 400), 0 fiyatla tavan aşma, ilvl/pdps/corrupted/count filtre kaybı, rune.*/sanctum.* manuel stat önekleri, yerinde takip düzenleme ve eksik silah/kalkan slot sınıfları düzeltildi.",
            ],
            "en": [
                "Fixed Empty 'Lineage Gems' & 8 Non-Core Categories (economy_client.py, dashboard_window.py): Selecting any non-core category from the dropdown now auto-loads it even when 'All Categories' is unchecked.",
                "Fixed 10× 7-Day Price Chart Scaling (sparkline.py): All-positive relative-% series matching change_7d now reconstruct accurately (e.g. Chaos Orb day-0: 9.88 Ex instead of 2.89 Ex).",
                "Fixed Stale Selection, Refresh Wipe, Race Condition & UI Freeze (dashboard_window.py, app.py): Enter / ⚡ Live now searches the typed query, economy refresh preserves active filters, monotonic sequence guard drops stale callbacks, and live-watch resolution runs off the UI thread.",
                "Eliminated Phantom Arbitrage & Added Lineage Gem Hint: Exact core currency ratios remove phantom +0.99% spreads; empty Lineage Gem Trade2 results display the Alva Currency Exchange tip.",
                "Core Trade2 Fixes (stat_matcher.py, item_parser.py, shop_tracker.py, pricer.py, trade_client.py, overlay_window.py): Quarterstaves→Warstaff, Unique name+type split & conflicting rarity drop, Superior/Exceptional prefix stripping, TrapTool mapping, Uncut Gem level parsing, prefix-only Magic bases, dual-res pseudo count, unidentified Unique shop queries, rolled Waystone/Tablet pricing, shared HTTP error formatting, %2F league encoding, and unmapped-currency warnings.",
                "Watcher, Live Studio & Upgrade Finder: Fixed invalid Watcher sample rule payload (HTTP 400), zero-price cap bypass, ilvl/pdps/corrupted/count round-trip loss, rune.*/sanctum.* manual stat IDs, in-place watch editing, and missing main/off-hand slot classes.",
            ],
            "zh": [
                "修复“血裔宝石”及其他 8 个非核心分类空白问题：即使未勾选“全部分类”，从下拉框选择任一非核心分类都会自动加载。",
                "修复 7 天价格图 10 倍缩放错误：全正相对百分比序列现已正确还原真实价格（如 Chaos Orb 第 0 天 9.88 Ex）。",
                "修复旧选中行误搜、刷新清空筛选、异步竞态与界面卡顿。",
                "消除核心通货四舍五入导致的虚假套利（+0.99%），血裔宝石空结果提示前往阿尔瓦通货交易所。",
                "核心 Trade2 修复：Quarterstaves→Warstaff、暗金拆分与稀有度冲突、Superior/Exceptional 前缀、TrapTool 识别、Uncut 宝石等级、仅前缀魔法底材、双抗 pseudo 统计、未鉴定暗金商店查询、有词缀地图/石碑定价、HTTP 详细错误提示与 lig `%2F` 编码。",
                "监控、实时筛选器与升级查找：修复监控示例规则无效 payload（HTTP 400）、零价绕过价格上限、ilvl/pdps/corrupted/count 往返丢失、rune.*/sanctum.* 词缀前缀、原地编辑监控以及缺失的武器/盾牌槽位类别。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.42.0",
        date="2026-12-22",
        title={
            "tr": "Daraltılmış Mini Dock Hızlı Hideout, Gerçek WS Durumu ve Yedek İlan Kontrolü",
            "en": "Collapsed Dock Quick Hideout, Truthful WS Auth Status & Fallback Polling",
            "zh": "折叠迷你停靠栏快捷藏身处、真实 WS 验证状态与备用轮询",
        },
        features={
            "tr": [
                "Daraltılmış Mini Dock Canlı + Hideout Şeridi (ingame_dock.py): Hızlı çubuk [PoE2 »] boyutuna küçültüldüğünde bile altında kompakt '⚡ / ⚡ N!' rozeti ve yeni eşya geldiğinde tek tıkla satıcının sığınağına ışınlayan 'Hideout' butonu görünür.",
                "Yedek HTTP İlan Kontrolü (Fallback Poll): GGG'nin resmi WebSocket canlı aramasının sessiz kaldığı/bildirim atladığı durumlarda her 45 saniyede bir en yeni (indexed desc) ilanları güvenli RateLimiter altında kontrol eden 'Yedek Kontrol' anahtarı ve her takip kartında tek tık '↻ Şimdi Kontrol Et' butonu eklendi.",
                "Canlı Tanılama Satırı (Diagnostics): Her takip kartının altında WS doğrulama durumu, gelen ID sayısı, son yedek kontrol saati/toplamı ve varsa /fetch hata mesajı canlı olarak gösterilir.",
            ],
            "en": [
                "Collapsed Mini Dock Live + Hideout Strip (ingame_dock.py): Even when collapsed to [PoE2 »], a compact '⚡ / ⚡ N!' pill and a 1-click 'Hideout' micro-button appear right beneath it whenever a new listing drops.",
                "Fallback HTTP Polling: Added a toggleable 'Fallback Poll' (45s safe interval respecting RateLimiter, sort=indexed desc) and a per-card '↻' manual check-now button to catch new listings when GGG's official WebSocket silently drops notifications.",
                "Per-Card Diagnostics Line: Displays live WS auth state, received ID count, last fallback poll timestamp/total, and any /fetch error right inside each watch card.",
            ],
            "zh": [
                "折叠迷你停靠栏实时+藏身处快捷条（ingame_dock.py）：即使折叠成 [PoE2 »]，下方仍保留紧凑的“⚡ / ⚡ N!”徽章，有新挂单时直接显示一键“藏身处”按钮。",
                "备用 HTTP 轮询：新增可开关的“备用轮询”（遵循限流、每 45 秒按 indexed desc 检查最新挂单）及每张卡片的“↻”手动立即检查按钮，应对官方 WebSocket 静默漏推。",
                "卡片实时诊断行：在每张监控卡片内直接显示 WS 验证状态、收到 ID 数、上次备用轮询时间/总数及 /fetch 错误信息。",
            ],
        },
        fixes={
            "tr": [
                "Gerçek WebSocket Durum Göstergesi (live_search_window.py): TCP bağlantısı açıldığı anda auth:true gelmeden yeşil '• CANLI' gösterilmesi düzeltildi; doğrulama gelene kadar sarı 'DOĞRULANIYOR…' gösterilir ve auth:false / error çerçeveleri açıkça raporlanır.",
                "Sessiz /fetch Hataları Düzeltildi (trade_client.py, app.py): fetch_listings_by_ids_detailed eklendi; HTTP 429/403/500 veya rate-limit hataları artık yutulmayıp ilgili takip kartında gösterilir.",
                "Gömülü 2 satırlık tablo yüksekliğine 4 px nefes payı eklenerek kenardaki hafif kaydırma çubuğu izi temizlendi.",
            ],
            "en": [
                "Truthful WebSocket Status (live_search_window.py): No longer shows green '• LIVE' before GGG sends auth:true; displays amber 'VERIFYING…' until verified and surfaces auth:false / error frames explicitly.",
                "No More Silent /fetch Failures (trade_client.py, app.py): Added fetch_listings_by_ids_detailed so HTTP 429/403/500 or rate-limit errors are surfaced directly on the watch card instead of silently returning empty lists.",
                "Added 4px extra vertical padding to embedded watch tables to remove the faint scrollbar track.",
            ],
            "zh": [
                "真实 WebSocket 状态（live_search_window.py）：在收到官方 auth:true 之前不再误显示绿色“• 实时”，而是显示黄色“验证中…”，并明确提示 auth:false 或错误帧。",
                "修复 /fetch 静默失败（trade_client.py、app.py）：新增 fetch_listings_by_ids_detailed，HTTP 429/403/500 或限流错误会直接显示在对应监控卡片上。",
                "为卡片内嵌表格增加 4px 底部留白，消除右侧微弱滚动条痕迹。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.41.0",
        date="2026-12-22",
        title={
            "tr": "Eşzamanlı Çoklu Canlı Takip, Oyun İçi Dock Rozeti ve Tek Tık Hideout",
            "en": "Multi-Watch Concurrent Live Market, In-Game Dock Pill & 1-Click Hideout",
            "zh": "多物品并发实时监控、游戏内停靠栏徽章与一键藏身处",
        },
        features={
            "tr": [
                "Çoklu Eşzamanlı Canlı Takip (live_search_window.py): Her arama artık kendi WebSocket oturumunu korur. Katlanabilir takip kartlarında eşya adı, okunabilir koşul etiketleri (nadirlik, kategori, maks fiyat, iLvl, stat aralıkları), '+N Yeni' sayacı ve o eşyaya ait son ilanlar doğrudan başlığın altında listelenir.",
                "Hızlı Yakalama (Quick-Snipe) Çubuğu: Pencerenin üst kısmında en yeni satılmamış ilan tek tıkla büyük 'Hideout' ve 'Trade ↗' butonlarıyla görünür.",
                "Net AÇIK/KAPALI Anahtar Tasarımı: 'Üstte Tut' (altın), 'Ses' (zümrüt) ve 'Filtreler' (mavi) butonları aktif/pasif durumlarını 0.1 saniyede ayırt edilebilecek yüksek kontrastlı stillerle gösterir.",
                "Oyun İçi Dock Canlı Rozeti & Tek Tık Hideout (ingame_dock.py): Hızlı Çubuk 2. satıra eklenen '⚡ Canlı / ⚡ N Yeni!' rozeti aktif takip ve yeni düşen ilan sayısını gösterir; yeni ilan geldiğinde yanında tek tıkla satıcının sığınağına ışınlayan 'Hideout' mikro butonu belirir.",
            ],
            "en": [
                "Multi-Watch Concurrent Live Market (live_search_window.py): Each search now keeps its own live WebSocket session. Collapsible watch cards display the item label, readable condition chips (rarity, category, max price, iLvl, stat ranges), '+N New' unread badge, and that item's latest listings directly beneath its header.",
                "Quick-Snipe Bar: Highlights the newest unsold live drop at the top with a large high-contrast 1-click 'Hideout' button and 'Trade ↗'.",
                "Unmistakable ON/OFF Toggle Styling: 'Pin on Top' (gold), 'Sound' (emerald), and 'Filters' (blue) toggles use distinct filled/muted styles so active state is readable at a glance.",
                "In-Game Dock Live Pill & 1-Click Hideout (ingame_dock.py): Added a compact '⚡ Live / ⚡ N New!' pill on row 2 of the In-Game Dock Bar showing active watch and unread counts, paired with a quick 'Hideout' micro-button whenever a new drop arrives.",
            ],
            "zh": [
                "多物品并发实时监控（live_search_window.py）：每个搜索现独立保持自己的 WebSocket 会话。可折叠监控卡片直接展示物品名、可读条件标签（稀有度、分类、最高价、物等、词缀范围）、“+N 新增”徽章，并在标题正下方列出该物品的最新挂单。",
                "顶部快捷抢购栏（Quick-Snipe）：在窗口顶部高亮显示最新未售挂单，提供醒目的一键“前往藏身处”和“Trade ↗”按钮。",
                "清晰的开关状态样式：“置顶”（金色）、“提示音”（翠绿）与“筛选”（蓝色）按钮采用高对比度开/关样式，一眼即可分辨当前状态。",
                "游戏内停靠栏实时徽章与一键藏身处（ingame_dock.py）：停靠栏第 2 行新增“⚡ 实时 / ⚡ N 新!”紧凑徽章，显示活动监控与未读数量；有新挂单时自动在旁显示一键“藏身处”微按钮。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.40.0",
        date="2026-12-22",
        title={
            "tr": "Filtreli Canlı (Live) Market Arama Stüdyosu",
            "en": "Filtered Live Market Search Studio",
            "zh": "带筛选条件的实时市集盯盘工作室",
        },
        features={
            "tr": [
                "Anlık Market Filtre Stüdyosu (live_search_window.py): Uygulama içi WebSocket Canlı Arama penceresine açılır/kapanır filtre paneli eklendi. Eşya adı, kategori, nadirlik, Maks Fiyat (Exalted / Chaos / Divine), iLvl ≥, Seviye ≤, DPS ≥ ve 'Sadece Anında' seçenekleriyle canlı markete düşen ilanları anında yakalayabilirsiniz.",
                "Stat / Affix Aralık Filtresi (+ Stat Ekle): Türkçe, İngilizce ve Çince aranabilir resmi PoE 2 stat kataloğundan istediğiniz kadar stat ekleyip Min / Maks aralığı belirleyebilirsiniz (örn. ateş direnci ≥ 30, life ≥ 70, attack speed ≥ 12).",
                "Fırsat Vurgusu & Üstündekileri Gizle: Belirlediğiniz Exalted/Chaos/Divine fiyat eşiğinin altındaki yeni ilanlar ★ [FIRSAT] etiketiyle yeşil vurgulanır ve sesli uyarı verir; dilerseniz kur çevrimi sonrası eşiği aşan ilanlar otomatik gizlenir.",
                "Tek Tık Erişim & Otomatik Doldurma: Piyasa Gezgini'ndeki yeni '⚡ Canlı Market' butonu filtre stüdyosunu doğrudan açar; herhangi bir aramadaki '⚡ Anlık' butonu da mevcut filtreleri otomatik doldurur.",
            ],
            "en": [
                "Live Market Filter Studio (live_search_window.py): Added a collapsible filter panel directly inside the WebSocket Live Search window with item name, category, rarity, Max Price (Exalted / Chaos / Divine), min iLvl, max req level, min DPS, and Instant Only controls.",
                "Stat / Affix Range Filters (+ Add Stat): Search the official TR/EN/ZH PoE 2 stat catalog and attach Min / Max bounds for any number of mods (e.g. fire resistance ≥ 30, life ≥ 70, attack speed ≥ 12).",
                "Deal Alerts & Hide Above Cap: Incoming listings priced at or below your converted Exalted/Chaos/Divine cap highlight green with a ★ [DEAL] badge and chime; optionally hide listings exceeding the cap.",
                "One-Click Studio & Auto-Prefill: Added the '⚡ Live Market' button in Market Explorer to launch custom live watches directly, and all existing '⚡ Live' buttons now prefill the Filter Studio.",
            ],
            "zh": [
                "实时市集筛选工作室（live_search_window.py）：在应用内 WebSocket 实时搜索窗口新增可折叠筛选面板，支持物品名、分类、稀有度、最高价（崇高石/混沌石/神圣石）、最低物等、最高需求等级、最低 DPS 与仅限直购。",
                "词缀数值区间筛选（+ 添加词缀）：支持 TR/EN/ZH 三语检索官方 PoE 2 词缀库，为任意词缀设置最小/最大数值范围（如火焰抗性 ≥ 30、生命 ≥ 70、攻速 ≥ 12）。",
                "低价高亮与超价隐藏：低于设定价格上限（按实时汇率折算）的新挂单会显示绿色 ★ [低价] 标记并提示音提醒，还可勾选隐藏超价挂单。",
                "一键打开与自动填充：市集浏览器新增“⚡ 实时市集”按钮；其他位置的“⚡ 实时”按钮也会自动将当前条件填入筛选面板。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.39.0",
        date="2026-12-22",
        title={
            "tr": "Piyasa Gezgini Canlı Aramada Tam Taban (Base Type) Eşleştirmesi Düzeltildi",
            "en": "Fixed Market Explorer Live Search Filtering Exact Unique Base Type",
            "zh": "修复市集浏览器实时查询未限定暗金底材（Base Type）的问题",
        },
        fixes={
            "tr": [
                "Taban Eşya Filtresi (stat_matcher.py): 'Painter's Servant (Runemastered Torn Gloves)' gibi aynı Unique'in farklı taban varyantları aranırken Trade2 sorgusuna artık 'type' (taban eşya adı) de gönderilir. Böylece ucuz düz 'Torn Gloves' ilanları yerine yalnızca seçilen varyantın gerçek ilanları listelenir.",
                "Serbest Metinden Taban Çıkarma: poe.ninja verisi olmasa bile 'Painter's Servant Runemastered Torn Gloves' yazıldığında hem Unique adı hem taban eşya adı birlikte ayrıştırılır; aynı düzeltme '⚡ Anlık' WebSocket aramasına da uygulanır.",
            ],
            "en": [
                "Exact Base Type Filter (stat_matcher.py): Searching a Unique variant such as 'Painter's Servant (Runemastered Torn Gloves)' now includes 'type' (the base item name) in the Trade2 query, preventing cheap plain 'Torn Gloves' listings from mixing in.",
                "Free-Text Unique + Base Extraction: Full names like 'Painter's Servant Runemastered Torn Gloves' resolve both name and base type even without poe.ninja data, benefiting both 'Live Search' and '⚡ Live' WebSocket watch.",
            ],
            "zh": [
                "精准底材过滤（stat_matcher.py）：查询 'Painter's Servant (Runemastered Torn Gloves)' 等不同底材暗金变体时，Trade2 请求现会同时传入 'type'（底材名称），不再混入廉价的普通 'Torn Gloves' 挂单。",
                "自由文本暗金+底材提取：即使没有 poe.ninja 数据，输入完整装备名也会同时解析暗金名与底材名，并同步生效于“⚡ 实时”WebSocket 搜索。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.38.0",
        date="2026-12-22",
        title={
            "tr": "Piyasa Gezgini: Akıllı Eşya Arama, 7 Günlük Değer Grafiği ve Canlı Satış Listesi",
            "en": "Market Explorer: Smart Item Search, 7-Day Price Chart & Live Trade2 Listings",
            "zh": "市集浏览器：智能物品搜索、7 日价格曲线与 Trade2 实时挂单",
        },
        features={
            "tr": [
                "Akıllı Eşya Eşleştirme (economy_client.py, stat_matcher.py): 'Painter's Servant Runemastered Torn Gloves' gibi uzun/ekli tam eşya adları artık doğrudan ilgili Unique / taban eşyayla eşleşir; hem poe.ninja fiyatı hem de Trade2 sorgusu doğru kurulur.",
                "Etkileşimli Son 7 Gün Değer Grafiği (sparkline.py): Piyasa Gezgini'nde seçilen veya aranan eşyanın Exalted/Divine fiyat eğrisi, Min/Ort/Maks kılavuz çizgileri ve fare ile üzerine gelince günlük fiyat/değişim (%) ipucu gösterilir. 7 günlük eğri yoksa canlı ilan min/medyan/maks aralığı çizilir.",
                "Canlı Satış Listesi (Trade2): '🔎 Canlı Ara' butonu veya Enter ile tüm eşyalar için canlı satış ilanları getirilir; her satırda önizleme kartı, 'Trade ↗' (resmi site), 'Hideout' / 'Fısıltı' ve üst barda gerçek zamanlı WebSocket '⚡ Anlık' butonu bulunur.",
            ],
            "en": [
                "Smart Item Matching (economy_client.py, stat_matcher.py): Full/prefixed item names such as 'Painter's Servant Runemastered Torn Gloves' now match the underlying Unique or base item automatically for both poe.ninja prices and Trade2 queries.",
                "Interactive 7-Day Price History Chart (sparkline.py): Displays Exalted/Divine 7-day trend curves with Min/Avg/Max gridlines and hover crosshair tooltips in Market Explorer; falls back to a live Min/Median/Max range bar when no 7-day sparkline is available.",
                "Live Listings Panel (Trade2): Click '🔎 Live Search' or press Enter for any item to inspect live listings with hover preview popups, per-row 'Trade ↗' and 'Hideout' / 'Whisper' actions, plus the real-time WebSocket '⚡ Live' button.",
            ],
            "zh": [
                "智能物品匹配（economy_client.py、stat_matcher.py）：输入“Painter's Servant Runemastered Torn Gloves”等完整/带词缀名称也能自动识别对应的暗金或底材，并精准构建 poe.ninja 与 Trade2 查询。",
                "交互式 7 日价格曲线（sparkline.py）：在市集浏览器中展示崇高石/神圣石 7 日走势、最低/均价/最高参考线与悬停十字准星提示；无 7 日曲线时自动显示实时挂单最低/中位/最高区间条。",
                "Trade2 实时挂单列表：点击“🔎 实时查询”或按回车即可查看任意物品的在售挂单，支持悬停预览卡片、每行“Trade ↗”与“藏身处 / 私聊”按钮以及“⚡ 实时”WebSocket 盯盘。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.37.0",
        date="2026-12-21",
        title={
            "tr": "Windows Veri Paketi Güncelleme '[WinError 5] Erişim Engellendi' Hatası Düzeltildi",
            "en": "Fixed Windows '[WinError 5] Access Denied' Hot-Data Update Error",
            "zh": "修复 Windows 更新数据包时出现“[WinError 5] 拒绝访问”错误",
        },
        fixes={
            "tr": [
                "Otomatik Yeniden Deneme ve Salt-Okunur Temizleme (data_updater.py): Windows Defender / Norton 360 gibi antivirüs taramaları nedeniyle geçici kilitlenen hot_data klasörü için yeniden deneme ve salt-okunur öznitelik temizleme eklendi.",
                "Yerinde Atomik Dosya Eşitleme Yedeği: Windows klasör yeniden adlandırmayı ('hot_data -> .hot_data_old_*') engellerse güncelleme artık hata vermeden dosyaları yerinde atomik olarak (manifest dosyasını en son yazarak) günceller ve eski kalıntı klasörleri temizler.",
                "Güvenli 'Paketli Veriye Dön': Antivirüs veya dosya kilidi olsa bile manifest önce kaldırılır ve kalan dosyalar güvenle temizlenir.",
            ],
            "en": [
                "Retry & Read-Only Clearing (data_updater.py): Added short retry backoff and read-only attribute clearing to handle transient locks from Windows Defender / Norton 360 during hot-data updates.",
                "In-Place Atomic File Sync Fallback: When Windows refuses to rename the 'hot_data' directory ('WinError 5'), updates now fall back to atomic per-file replacement (writing the manifest last) and clean up stale scratch folders.",
                "Resilient 'Revert to Bundled Data': Removes the manifest first and safely clears remaining files even when a folder handle is transiently locked.",
            ],
            "zh": [
                "重试与只读属性清理（data_updater.py）：针对 Windows Defender / Norton 360 扫描导致的临时锁定，增加自动重试与只读属性清理。",
                "原地原子文件同步回退：当 Windows 阻止重命名 'hot_data' 目录（WinError 5）时，自动改用逐文件原子替换（最后写入 manifest）并清理残留临时目录。",
                "更稳定的“恢复内置数据”：优先移除 manifest，并在目录被短暂锁定时安全清理文件。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.36.0",
        date="2026-12-20",
        title={
            "tr": "Hideout / Fısıltı API Hata Mesajları Türkçeleştirildi (TR / EN / ZH)",
            "en": "Localized Hideout / Whisper API Error Messages (TR / EN / ZH)",
            "zh": "本地化藏身处/密语 API 错误提示（TR / EN / ZH）",
        },
        features={
            "tr": [
                "Anlaşılır Hideout Hata Mesajları: 'Resource not found; Item no longer available' gibi İngilizce API yanıtları artık 'Bu ilan satılmış veya artık mevcut değil.' şeklinde Türkçe (ve EN / ZH) gösterilir.",
                "Kapsamlı Hata Eşleme: Satıcı çevrimdışı, DND, Hideout dolu/kapalı, oyunda aktif karakter yok, jeton süresi dolmuş, hız limiti (429), oturum geçersiz (401), engelli (403), fiyat değişti ve bağlantı/zaman aşımı hataları yerelleştirildi.",
                "Satılmış İlanda Tarayıcı Açılmaz: 'Item no longer available' yanıtında gereksiz yere Trade sitesi sekmesi açmak yerine doğrudan uyarı gösterilir.",
            ],
            "en": [
                "Friendly Hideout Error Messages: Raw GGG API responses like 'Resource not found; Item no longer available' are now cleanly localized in TR / EN / ZH.",
                "Full Error Coverage: Mapped seller offline, DND, Hideout unavailable/full, not in game, expired token, rate limit (429), unauthorized (401), forbidden (403), price changed, and timeout/connection errors.",
                "No Unnecessary Browser Popups on Sold Items: When a listing reports 'no longer available', the app shows the notice directly instead of opening a dead Trade page.",
            ],
            "zh": [
                "友好藏身处错误提示：“Resource not found; Item no longer available”等英文 API 错误现自动显示为清晰的 TR / EN / ZH 本地化提示。",
                "全面错误映射：支持卖家离线、DND、藏身处已满/关闭、未进入游戏、令牌过期、请求过频（429）、未授权（401）、被拦截（403）、价格变动及超时/连接错误。",
                "已售物品不再误开浏览器：接口返回物品已下架时直接提示，避免打开失效页面。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.35.0",
        date="2026-12-20",
        title={
            "tr": "3. Silah Seti Desteği (Silah Seti I / II / III)",
            "en": "Weapon Set III Support (I / II / III)",
            "zh": "新增第三武器组支持（武器组 I / II / III）",
        },
        features={
            "tr": [
                "Paperdoll I / II / III Sekmeleri: Ascendancy ile 3. silah setine sahip karakterler için silah ve ikinci el yuvalarının üstündeki sekmeler I / II / III olarak güncellendi. Pasif setlerde eşya varsa altın nokta göstergesi görünür.",
                "Akıllı Yapıştırma Yönlendirmesi: 'Panodan Ekle (Ctrl+C)' artık Silah (Ana El), Silah II (Ana El), Silah III (Ana El) ve İkinci El / II / III arasında aktif sekmeye göre otomatik yönlendirilir ve diğer setleri ezmez.",
                "Build Profili İzolasyonu: Build Sekmesi direnç/stat hesaplamaları artık Set I, II ve III'ü birbirinden tamamen izole eder.",
                "TR / EN / ZH Yerelleştirme: Yeni 'Silah III (Ana El)' ve 'İkinci El III' yuva adları üç dilde eklendi.",
            ],
            "en": [
                "Paperdoll I / II / III Tabs: Updated the brass tabs docked above mainhand and offhand slots to I / II / III for Ascendancies with a 3rd weapon set, keeping gold indicator pips for inactive equipped sets.",
                "Smart Paste Routing: 'Add from Clipboard (Ctrl+C)' now routes weapons and offhands across Set I, II, and III respecting the active tab without overwriting existing sets.",
                "Build Profile Isolation: Build Tab resistance/stat aggregation now properly isolates Weapon Sets I, II, and III.",
                "TR / EN / ZH Localization: Added 'Weapon III (Main)' and 'Off-Hand III' slot labels in all three languages.",
            ],
            "zh": [
                "纸娃娃 I / II / III 标签：为拥有第三武器组的升华职业将主/副手上方标签更新为 I / II / III，非当前组有装备时显示金色圆点提示。",
                "智能粘贴路由：“从剪贴板添加 (Ctrl+C)”现支持在武器组 I / II / III 之间按当前标签自动分配，不会覆盖已有武器组。",
                "构筑档案隔离：构筑标签页的抗性与属性汇总现完全隔离武器组 I / II / III。",
                "TR / EN / ZH 多语言：新增“主手武器 III”与“副手 III”栏位翻译。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.34.0",
        date="2026-12-20",
        title={
            "tr": "İkinci Silah / İkinci El Yapıştırınca Ezilme Hatası Düzeltildi (Silah Seti I / II)",
            "en": "Fixed Second Weapon / Offhand Overwriting Slot I on Paste (Weapon Set I / II)",
            "zh": "修复粘贴第二把武器/副手时覆盖主栏位的问题（武器组 I / II）",
        },
        fixes={
            "tr": [
                "Otomatik Silah Seti II Algılama (upgrade_finder.py): 'Silah (Ana El)' doluyken farklı bir ikinci silah yapıştırıldığında artık birincisini ezmek yerine otomatik 'Silah II (Ana El)' slotuna kaydedilir. Aynı kural 'İkinci El' / 'İkinci El II' (kalkan, odak, sadak vb.) için de geçerlidir.",
                "Aktif Set Sekmesine Saygı (app.py): 'Panodan Ekle (Ctrl+C)' tıklandığında karakter ekranında Set II sekmesi açıksa eşya doğrudan Set II'ye eklenir. Aynı isimli silah tekrar yapıştırıldığında mevcut yuvası güncellenir.",
            ],
            "en": [
                "Smart Weapon Set II Routing (upgrade_finder.py): Pasting a different second weapon when 'Silah (Ana El)' is already occupied now saves into 'Silah II (Ana El)' instead of overwriting Set I. Same applies to 'İkinci El' / 'İkinci El II' offhands.",
                "Respects Active Weapon Set Tab (app.py): Clicking 'Add from Clipboard (Ctrl+C)' while viewing Set II places the weapon/offhand directly into Set II; re-pasting the same item updates its slot in place.",
            ],
            "zh": [
                "智能识别武器组 II（upgrade_finder.py）：主武器栏已有装备时，粘贴另一把不同武器会自动存入“武器组 II”，不再覆盖原武器；副手（盾牌/法器/箭袋等）同样适用。",
                "尊重当前武器组标签（app.py）：在武器组 II 标签页点击“从剪贴板添加 (Ctrl+C)”会直接存入武器组 II；重复粘贴同名装备则原地更新。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.33.0",
        date="2026-12-20",
        title={
            "tr": "Üst Barda Sürüm Rozeti & POESESSID Yanında Hızlı 'Kaydet' Butonu",
            "en": "Header Version Badge & Inline POESESSID 'Save' Button",
            "zh": "顶部栏版本徽章与 POESESSID 快捷“保存”按钮",
        },
        features={
            "tr": [
                "Üst Başlık Sürüm Rozeti: Kontrol Paneli üst barında marka adının hemen yanında tıklanabilir sürüm rozeti (v1.33.0) eklendi; tıklandığında Yenilikler / Sürüm Notları penceresi açılır.",
                "Ayarlar → POESESSID Hızlı 'Kaydet' Butonu: Alta kaydırmaya gerek kalmadan POESESSID satırının hemen yanına 'Kaydet' butonu ve satır içi onay mesajı eklendi (TR/EN/ZH).",
            ],
            "en": [
                "Header Version Badge: Added a clickable version pill (v1.33.0) beside the brand title in the Dashboard header bar; clicking opens the Release Notes dialog.",
                "Settings → Inline POESESSID 'Save' Button: Added a quick 'Save' button and inline confirmation label right beside the POESESSID input so users don't have to scroll down (TR/EN/ZH).",
            ],
            "zh": [
                "顶部栏版本徽章：在主面板顶部标题旁新增可点击的版本徽章（v1.33.0），点击即可打开更新日志窗口。",
                "设置 → POESESSID 快捷“保存”按钮：在输入框旁直接新增“保存”按钮与行内保存提示，无需向下滚动（TR/EN/ZH）。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.32.0",
        date="2026-12-20",
        title={
            "tr": "Uygulama İçi Gerçek Zamanlı WebSocket Anlık Arama (Live Search) Penceresi",
            "en": "In-App Real-Time WebSocket Live Search Window",
            "zh": "应用内 WebSocket 实时搜索（Live Search）窗口",
        },
        features={
            "tr": [
                "Uygulama İçi Canlı Arama (live_search_window.py): PySide6.QtWebSockets ile doğrudan wss://pathofexile2.com/api/trade/live/poe2/... bağlantısı kurar. Yükseltme Bul, Özel Arama, Ascendancy ve Ctrl+D Overlay'deki tüm '⚡ Anlık' butonları artık tarayıcı yerine uygulama içi canlı arama penceresini açar.",
                "Anlık İlan Akışı & Tek Tık Aksiyon: Yeni gelen ilanlar sesli bildirimle tablonun en üstüne eklenir; her satırda doğrudan 'Hideout' ve 'Trade ↗' butonları, satılan ilanlarda ise otomatik '[SATILDI]' işaretlemesi yer alır.",
                "'📌 Üstte Tut', '🔔 Ses', 'Durdur/Başlat' ve 'Tarayıcıda Aç ↗' kontrolleri eklendi. POESESSID yoksa veya HTTP 401/403 dönerse doğrudan Ayarlar'a götüren net uyarı banner'ı gösterilir (TR/EN/ZH).",
                "PyInstaller Paketleme: Windows kurulum ve taşınabilir ZIP paketleri için PySide6.QtWebSockets ve PySide6.QtNetwork explicit hiddenimport olarak eklendi.",
            ],
            "en": [
                "In-App Live Search Window (live_search_window.py): Connects directly to wss://pathofexile2.com/api/trade/live/poe2/... using native PySide6.QtWebSockets. All '⚡ Live' buttons in Upgrade Finder, Custom Search, Ascendancy, and Ctrl+D Overlay now open inside the app.",
                "Real-Time Feed & 1-Click Actions: New listings appear at the top with optional beep alert, 1-click 'Hideout' and 'Trade ↗' buttons, and automatic '[SOLD]' dimming when the server emits 'gone'.",
                "Includes '📌 Pin on Top', '🔔 Sound', 'Start/Stop', and 'Open in Browser ↗' controls plus clear POESESSID / HTTP 401 / 403 banners (TR/EN/ZH).",
                "Windows Packaging: Explicitly added PySide6.QtWebSockets and PySide6.QtNetwork to PyInstaller hiddenimports.",
            ],
            "zh": [
                "应用内实时搜索窗口（live_search_window.py）：基于原生 PySide6.QtWebSockets 直连 wss://pathofexile2.com/api/trade/live/poe2/...。升级查找、自定义搜索、升华试炼及 Ctrl+D 悬浮窗中的“⚡ 实时”按钮现均在应用内打开。",
                "实时推送与一键操作：新挂单置顶显示并支持提示音，每行提供“Hideout”与“Trade ↗”按钮；收到 'gone' 时自动标记“[已售]”。",
                "提供“📌 置顶”、“🔔 提示音”、“开始/停止”及“在浏览器打开 ↗”按钮，并在缺少 POESESSID 或 HTTP 401/403 时显示明确提示（TR/EN/ZH）。",
                "Windows 打包：在 PyInstaller hiddenimports 中显式加入 PySide6.QtWebSockets 与 PySide6.QtNetwork。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.31.0",
        date="2026-12-20",
        title={
            "tr": "PoE 2 1.0 Trade API (pathofexile2.com) Geçişi & Hideout Hata Teşhisi Düzeltmesi",
            "en": "PoE 2 1.0 Trade API (pathofexile2.com) Migration & Hideout Diagnostics Fix",
            "zh": "迁移至 PoE 2 1.0 官方交易域名 (pathofexile2.com) 与藏身处诊断修复",
        },
        fixes={
            "tr": [
                "Trade API Adresi Güncellendi (pathofexile2.com/api/trade/*): PoE 2 1.0 ile eski www.pathofexile.com/api/trade2/* uçları HTTP 403 döndürüyordu. Arama, ilan çekme, stat kataloğu, dükkan takibi ve doğrudan Hideout ışınlanma (whisper) artık resmi pathofexile2.com/api/trade/* adresini kullanıyor.",
                "Eski Anonim Çerez Çakışması Giderildi: POESESSID güncellendiğinde httpx çerez deposundaki eski anonim oturum çerezleri temizleniyor.",
                "Gerçek Hideout Hata Mesajları: Boş POESESSID, geçersiz/yanlış domain POESESSID (HTTP 401), sunucu/Cloudflare engeli (HTTP 403) ve ilanda hideout_token olmaması (arama yenileme gerekli) artık ayrı ve net mesajlarla bildiriliyor.",
                "Uygulama İçi POESESSID Rehberi Güncellendi: Bağlantı ve 4 adım artık doğru çerez alanı olan https://pathofexile2.com adresini gösteriyor ve kaydettikten sonra aramayı yenilemeyi hatırlatıyor (TR/EN/ZH).",
            ],
            "en": [
                "Migrated Trade API to pathofexile2.com/api/trade/*: Legacy www.pathofexile.com/api/trade2/* endpoints returned HTTP 403 on PoE 2 1.0. Search, fetch, stats, My Shop, and direct Hideout whisper now target pathofexile2.com/api/trade/*.",
                "Cleared Stale Anonymous Cookies: set_poesessid() clears httpx's cookie jar so earlier anonymous cookies never collide with your real POESESSID.",
                "Specific Hideout Diagnostics: Distinguishes empty POESESSID, HTTP 401 (invalid/expired/wrong domain), HTTP 403 (server/Cloudflare block), and missing hideout_token (re-run search).",
                "Updated In-App POESESSID Guide: Points button and steps to https://pathofexile2.com and reminds users to re-run search after saving (TR/EN/ZH).",
            ],
            "zh": [
                "交易 API 迁移至 pathofexile2.com/api/trade/*：PoE 2 1.0 上旧的 www.pathofexile.com/api/trade2/* 会返回 HTTP 403，现已全部切换至 pathofexile2.com/api/trade/*（含搜索、详情、词缀、商店与藏身处传送）。",
                "清理旧匿名 Cookie：更新 POESESSID 时清空 httpx Cookie 缓存，防止与真实会话冲突。",
                "精准藏身处错误提示：区分未填写 POESESSID、HTTP 401（无效/过期/域名错误）、HTTP 403（服务器/Cloudflare 拦截）以及缺少 hideout_token（请重新搜索）。",
                "更新应用内 POESESSID 指南：链接与步骤现指向 https://pathofexile2.com，并提示保存后重新搜索（TR/EN/ZH）。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.30.0",
        date="2026-12-20",
        title={
            "tr": "PoE 2 1.0 Eşsiz Eşya Arama (Sable Edge vb.) + Uygulama İçi POESESSID Rehberi",
            "en": "PoE 2 1.0 Unique Item Search (Sable Edge, etc.) + In-App POESESSID Guide",
            "zh": "PoE 2 1.0 暗金装备搜索（Sable Edge 等）+ 应用内 POESESSID 获取指南",
        },
        features={
            "tr": [
                "Ayarlar → Uygulama İçi POESESSID Rehberi: POESESSID alanına göster/gizle (👁) butonu, '? Nasıl bulunur?' / 'Rehberi gizle' açılır-kapanır kartı, 4 adımlı tarayıcı rehberi, güvenlik notu ve tek tık 'pathofexile.com Aç ↗' butonu eklendi (TR/EN/ZH). Boşken açık, doldurulunca otomatik kapalı gelir.",
                "Yükseltme Bul → Eşsiz (Unique) Eşya Önerileri ve Otomatik Nadirlik: Sınıf bazlı isim listesine uyumlu Unique eşyalar da eklendi. Bilinen bir Unique eşya adı arandığında Nadirlik 'Rare / Magic' veya 'Sadece Rare' ise otomatik 'Sadece Unique' yapılır.",
                "Nadirlik Etiketi Netleştirildi: 'Sadece Normal' seçeneği 'Sadece Normal (Beyaz)' olarak güncellendi (TR/EN/ZH).",
            ],
            "en": [
                "Settings → In-App POESESSID Guide: Added show/hide (👁) toggle, collapsible '? How to find?' guide card with the 4 browser steps, security note, and 'Open pathofexile.com ↗' button (TR/EN/ZH). Automatically expands when empty and collapses once configured.",
                "Upgrade Finder → Unique Name Suggestions & Auto-Rarity: Class dropdown now includes matching Unique items, and searching a known Unique auto-switches Rarity from 'Non-Unique'/'Rare Only' to 'Unique Only'.",
                "Clearer Normal Rarity Label: Renamed 'Normal Only' to 'Normal Only (White)' (TR/EN/ZH).",
            ],
            "zh": [
                "设置 → 应用内 POESESSID 指南：新增显示/隐藏（👁）按钮、可折叠“? 如何获取？”说明卡片（含 4 步浏览器教程与安全提示）及“打开 pathofexile.com ↗”按钮（TR/EN/ZH）。为空时自动展开，保存后自动折叠。",
                "升级查找 → 暗金物品下拉推荐与自动切换稀有度：分类下拉框现已包含对应暗金物品；搜索已知暗金名称时，会自动将稀有度从“非暗金/仅稀有”切换为“仅暗金”。",
                "普通稀有度文案更清晰：将“仅普通 (Normal)”更新为“仅普通 (白色)”（TR/EN/ZH）。",
            ],
        },
        fixes={
            "tr": [
                "PoE 2 1.0 Eşsiz Eşya Kataloğu Güncellendi (item_names.json): poe2db.tw üzerinden eksik 13 yeni eşsiz eşya (Sable Edge, Echo of Kalandra, Belmund's Bane, Molten Tenet, Cradle of Blood vb.) ve 4 yeni taban (Covetous Blade, Primordial Blade, Winged Dagger, Anemic Flask) eklendi. Artık 'Sable Edge' araması 'Rare / Magic' filtresinde takılı kalmadan doğrudan Unique sorgusu üretir.",
                "İsimli Aramada 0 Sonuç İpucu: Özel aramada eşya adı varken ilan bulunamazsa Nadirlik ('Sadece Unique'/'Tümü') ve Maks. Bütçe / Divine kontrolünü hatırlatan özel uyarı gösterilir.",
            ],
            "en": [
                "Updated PoE 2 1.0 Unique Catalog (item_names.json): Synced 13 missing PoE 2 1.0 uniques (including Sable Edge, Echo of Kalandra, Belmund's Bane, Molten Tenet, Cradle of Blood) and 4 new bases (Covetous Blade, Primordial Blade, Winged Dagger, Anemic Flask) from poe2db.tw so named unique searches no longer get blocked by 'nonunique'.",
                "Named Zero-Result Hint: Empty custom searches with an item name now suggest checking Rarity ('Unique Only'/'Any') and Max Budget / Divine currency.",
            ],
            "zh": [
                "更新 PoE 2 1.0 暗金目录（item_names.json）：从 poe2db.tw 补充了 13 件缺失的新暗金（含 Sable Edge、Echo of Kalandra、Belmund's Bane、Molten Tenet、Cradle of Blood 等）及 4 种新底材（Covetous Blade、Primordial Blade、Winged Dagger、Anemic Flask），避免被“非暗金”过滤拦截。",
                "按名称搜索无结果提示：自定义搜索填写物品名称但无挂单时，会提示检查稀有度（“仅暗金”/“全部”）以及最高预算/神圣石单位。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.29.0",
        date="2026-12-20",
        title={
            "tr": "Özel Affix / Mod Arama: 'Sadece Magic' & 'Sadece Normal' Nadirlik Seçenekleri",
            "en": "Custom Affix / Mod Search: 'Magic Only' & 'Normal Only' Rarity Filters",
            "zh": "自定义词缀搜索：新增“仅魔法 (Magic)”与“仅普通 (Normal)”稀有度选项",
        },
        features={
            "tr": [
                "Yükseltme Bul → Özel Affix / Mod Ara Nadirlik Listesi: Mevcut 'Rare / Magic', 'Sadece Rare', 'Sadece Unique' ve 'Tümü' seçeneklerine ek olarak 'Sadece Magic' ve crafting tabanı arayanlar için 'Sadece Normal' eklendi (TR/EN/ZH).",
            ],
            "en": [
                "Upgrade Finder → Custom Affix / Mod Search Rarity Dropdown: Added 'Magic Only' and 'Normal Only' alongside 'Non-Unique', 'Rare Only', 'Unique Only', and 'Any' (TR/EN/ZH).",
            ],
            "zh": [
                "升级查找 → 自定义词缀搜索稀有度下拉框：在原有选项基础上新增“仅魔法 (Magic)”与“仅普通 (Normal)”（TR/EN/ZH）。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.28.0",
        date="2026-12-20",
        title={
            "tr": "Lineage Support Gem (Guatelitzi's Ablation vb.) Anlık Fiyat Sorgulama Düzeltmesi",
            "en": "Lineage Support Gem (Guatelitzi's Ablation, etc.) Economy Pricing Fix",
            "zh": "修复血裔辅助宝石（Guatelitzi's Ablation 等）查价",
        },
        fixes={
            "tr": [
                "Lineage Support Gem Fiyat Eşleştirmesi (pricer.py): Support Gems / Skill Gems / Spirit Gems ve Gem nadirliğindeki eşyalar artık poe.ninja LineageSupportGems (Currency Exchange) kataloğunda aranıyor; 'Guatelitzi's Ablation' gibi Lineage Support Gem'lerde Ctrl+D doğrudan Exalted / Divine / Chaos fiyatını gösterir.",
                "Açıklayıcı Boş İlan Uyarısı: Normal Merchant sekmesinde 0 ilan döndüğünde 'Bazı modların işaretini kaldırıp tekrar deneyin' yerine Lineage Support Gem'lerin oyun içi Currency Exchange (Alva / Döviz Borsası) üzerinden alınıp satıldığını açıklayan net uyarı gösterilir (TR/EN/ZH).",
            ],
            "en": [
                "Lineage Support Gem Economy Lookup (pricer.py): Support Gems / Skill Gems / Spirit Gems and Gem-rarity items now query poe.ninja's LineageSupportGems (Currency Exchange) catalog so Ctrl+D immediately shows Exalted / Divine / Chaos pricing for gems like Guatelitzi's Ablation.",
                "Clear Empty-Listing Hint: When Merchant stash tabs return 0 results for a Support Gem, the overlay explains that Lineage Support Gems are traded via Alva's in-game Currency Exchange instead of suggesting to uncheck mods (TR/EN/ZH).",
            ],
            "zh": [
                "血裔辅助宝石行情匹配（pricer.py）：辅助/技能/精魂宝石与 Gem 稀有度物品现会自动查询 poe.ninja 的 LineageSupportGems（通货交易所）数据，按 Ctrl+D 可直接显示崇高/神圣/混沌参考价。",
                "更清晰的空结果提示：当普通商人仓库页返回 0 条挂单时，悬浮窗会提示血裔辅助宝石通过阿尔瓦通货交易所交易，而非提示取消词缀（TR/EN/ZH）。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.27.0",
        date="2026-12-20",
        title={
            "tr": "Tüm Aramalarda Anlık Arama (/live), Ascendancy Filtreleri & Hideout Geri Bildirim Düzeltmesi",
            "en": "One-Click Live Search (/live) Everywhere, Ascendancy Filters & Hideout Feedback Fix",
            "zh": "全局一键实时搜索 (/live)、升华筛选增强与藏身处提示修复",
        },
        features={
            "tr": [
                "Tüm Aramalarda Tek Tık '⚡ Anlık' (Live Search): Overlay (Ctrl+D), Yükseltme Bul (mevcut & özel mod), Ascendancy ve Live Watcher aramaları tek tıkla PoE 2 1.0'ın canlı arama destekli resmi alan adına (https://pathofexile2.com/trade/search/poe2/.../{query_id}/live) dönüştürülür.",
                "Ascendancy Min. Fiyat & Alternatif Para Birimleri: 1 Ex kapışılan ilanları elemek için Min–Maks Bütçe aralığı ile Orb of Chance, Alchemy, Regal ve Vaal para birimi filtreleri eklendi; Fiyat hücresinde orijinal para birimi (ör. '1 Ch') ve tooltip içinde Exalted karşılığı gösterilir.",
                "Ascendancy 'Fee' (Altın) & 'Yaş' Sütunları: Sonuç tablosuna Gold ücreti ve listeleme yaşı sütunları eklendi (12 sürüklenebilir Interactive sütun, otomatik hafıza & Düzeni Sıfırla uyumlu).",
            ],
            "en": [
                "One-Click '⚡ Live' Search Everywhere: Converts Overlay (Ctrl+D), Upgrade Finder (equipped & custom), Ascendancy, and Live Watcher searches to the official PoE 2 1.0 live-search host (https://pathofexile2.com/trade/search/poe2/.../{query_id}/live).",
                "Ascendancy Min Price & Alt Currencies: Added Min–Max Budget range to skip sniped 1 Ex listings plus Orb of Chance, Alchemy, Regal, and Vaal filters; Price cells show original currency (e.g., '1 Ch') with Exalted estimate in tooltips.",
                "Ascendancy 'Fee' (Gold) & 'Age' Columns: Added Gold fee and listing age columns (all 12 columns drag-resizable, persisted, and resettable).",
            ],
            "zh": [
                "全局一键“⚡ 实时”搜索：支持将悬浮窗 (Ctrl+D)、升级查找（已装备与自定义）、升华搜索与监控列表一键转为 PoE 2 1.0 官方实时搜索地址（https://pathofexile2.com/trade/search/poe2/.../{query_id}/live）。",
                "升华最低价格与更多通货筛选：新增最低–最高预算区间（过滤 1 Ex 秒抢单）及机会石、点金石、富豪石、瓦尔宝珠筛选；价格栏显示原通货并在悬停提示中显示崇高折算。",
                "升华“费用”(金币)与“上架”列：新增金币手续费与上架时间列（全部 12 列可手动拖拽调整并记忆）。",
            ],
        },
        fixes={
            "tr": [
                "Ascendancy Hideout Geri Bildirim Düzeltmesi: Ascendancy sekmesinde Hideout butonuna basıldığında POESESSID eksik/süresi doldu, in_demand ve başarı mesajları artık yanlışlıkla Yükseltme sekmesine değil doğrudan Ascendancy durum çubuğuna yazılır; Hideout butonuna açıklayıcı tooltip eklendi.",
                "Watcher Trade Bağlantı Düzeltmesi: Live Watcher'da satıcı linki boş olduğunda eksik argümanla çağrılan build_trade_site_url hatası giderildi.",
            ],
            "en": [
                "Ascendancy Hideout Feedback Fix: Clicking Hideout on the Ascendancy tab now displays POESESSID missing/expired, in_demand, and success messages directly in the Ascendancy status bar instead of routing to the Upgrade tab, with a clear button tooltip.",
                "Watcher Trade Link Fix: Fixed missing query_payload argument when a watch hit has no seller_url.",
            ],
            "zh": [
                "修复升华藏身处提示路由：在升华页点击 Hideout 时，POESESSID 缺失/过期、高需求与成功状态现在直接显示在升华状态栏，并补充按钮说明提示。",
                "修复监控页链接回退：修复监控命中缺少 seller_url 时 build_trade_site_url 缺少参数的问题。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.26.0",
        date="2026-12-20",
        title={
            "tr": "Ascendancy Tablosunda Elle Ayarlanabilir & Kaydedilen Sütun Genişlikleri",
            "en": "Resizable & Persistent Column Widths in Ascendancy Table",
            "zh": "升华表格支持手动拖拽调整列宽并自动记忆",
        },
        features={
            "tr": [
                "Serbestçe Sürüklenebilen 10 Sütun: Ascendancy sonuç tablosundaki tüm sütunlar (Fiyat, Tür, İsim, Area Lv, Trials, Asc. Puan, Ödül / Modlar, Risk, Satıcı, İşlem) sabit/Stretch moddan çıkarılıp Interactive moda alındı; tüm başlık çizgileri elle daraltılıp genişletilebilir.",
                "Kesilmeyen Varsayılan Genişlikler: '119.4...' ve 'GÜVE...' gibi kesilmeleri önleyen dengeli varsayılan genişlikler eklendi (Fiyat: 82px, Tür: 70px, İsim: 146px, Ödül/Modlar: 152px, Risk: 76px, Satıcı: 114px, İşlem: 134px) ve akıcı piksel bazlı yatay kaydırma açıldı.",
                "Otomatik Hafıza & Sıfırlama: Kullanıcının ayarladığı sütun genişlikleri ve sağ rehber paneli splitter oranı otomatik olarak kaydedilir, yeniden açılışta ve dil değişiminde korunur, 'Düzeni Sıfırla' butonuyla varsayılana döner.",
            ],
            "en": [
                "All 10 Columns Interactive: Every column in the Ascendancy results table (Price, Type, Name, Area Lv, Trials, Asc. Pts, Reward / Mods, Risk, Seller, Action) is now manually drag-resizable.",
                "Truncation-Free Defaults: Balanced default widths prevent clipped prices and badges ('146.0 Ex', 'SAFE'/'CAUTION'/'DANGER') with smooth per-pixel horizontal scrolling.",
                "Persistent Layout & Reset: Custom column widths and the guide panel splitter ratio are automatically saved, restored across restarts/language switches, and resettable via 'Reset Layout'.",
            ],
            "zh": [
                "全部 10 列可手动拖拽：升华结果表的所有列（价格、类型、名称、区域等级、试炼次数、升华点、奖励/词缀、风险、卖家、操作）现均支持手动调整列宽。",
                "防截断默认列宽：优化各列默认宽度避免价格与风险徽章被截断，并开启平滑按像素水平滚动。",
                "自动记忆与重置：自定义列宽与右侧指南分栏比例会自动保存并在重启/切换语言后保留，可通过“重置布局”一键恢复。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.25.0",
        date="2026-12-20",
        title={
            "tr": "Reinstall'suz Sıcak Veri Güncelleme — Faz 3 Tamamlandı (6/6)",
            "en": "Reinstall-Free Hot Data Pack Updates — Phase 3 Complete (6/6)",
            "zh": "免重装热数据更新 — 第 3 阶段完成（6/6）",
        },
        features={
            "tr": [
                "Reinstall'suz Sıcak Veri Paketi Güncelleyici (data_updater.py): .exe yeniden kurmadan core_stats, item_names, base_icons, craft_pools, cheatsheets ve çok dilli client_maps sözlükleri (~1.27 MB, 16 JSON dosyası) tek tıkla güncellenir.",
                "Sıkı Güvenlik & Atomik Kurulum: İndirme boyutu sınırı (50 MB), paket geneli ve dosya bazlı SHA-256 doğrulama, zip-slip / symlink / JSON bozulma koruması, atomik dizin değişimi ve başarısızlıkta otomatik geri dönüş.",
                "Anında Bellek İçi Yeniden Yükleme: Güncelleme veya geri dönüş sonrası StatMatcher, item_parser taban sınıf önbelleği, BaseIconResolver, craft_pools, client_normalizer ve CheatSheetOverlay yeniden başlatma gerekmeden tazelenir.",
                "Ayarlar → Güncellemeler Kontrol Satırı: Aktif veri sürümü rozeti (Veri: Paketli / Veri: v...), 'Veri Paketini Güncelle' ve 'Paketli Veriye Dön' butonları ile TR/EN/ZH tam dil desteği eklendi.",
                "CI Otomasyonu: GitHub Releases artık her sürümde poe2-data-bundle.zip ve data-manifest.json dosyalarını da otomatik üretip SHA256SUMS.txt'ye ekler (Faz 3: 6/6 tamamlandı!).",
            ],
            "en": [
                "Reinstall-Free Hot Data Pack Updater (data_updater.py): Update core_stats, item_names, base_icons, craft_pools, cheatsheets, and multilingual client_maps (~1.27 MB, 16 JSON files) in one click without reinstalling the .exe.",
                "Strict Security & Atomic Install: 50 MB download cap, whole-bundle and per-file SHA-256 verification, zip-slip / symlink / corrupt-JSON rejection, atomic directory swap, and clean rollback on failure.",
                "Instant In-Memory Hot Reload: Refreshes StatMatcher, item_parser base class cache, BaseIconResolver, craft_pools, client_normalizer, and CheatSheetOverlay immediately after update or rollback with no restart required.",
                "Settings → Updates Controls: Added active data version badge (Data: Bundled / Data: v...), 'Update Data Pack' and 'Revert to Bundled' buttons with full TR/EN/ZH localization.",
                "CI Automation: GitHub Releases now automatically attach poe2-data-bundle.zip and data-manifest.json verified inside SHA256SUMS.txt (Phase 3: 6/6 complete!).",
            ],
            "zh": [
                "免重装热数据包更新器（data_updater.py）：无需重装 .exe，一键更新词缀、物品名、底材图标、工艺池、速查表及多语言词典（约 1.27 MB，16 个 JSON 文件）。",
                "严格校验与原子替换：支持 50 MB 上限、整包与逐文件 SHA-256 校验、防 zip-slip / 符号链接 / 损坏 JSON 检测、原子目录切换与失败回滚。",
                "即时内存热重载：更新或恢复内置后，立即刷新 StatMatcher、物品底材缓存、图标解析器、工艺池、语言字典与速查表，无需重启。",
                "设置 → 更新面板控件：新增数据包版本徽章、'更新数据包'与'恢复内置数据'按钮，完整支持中/英/土三语。",
                "CI 自动发布：GitHub Releases 现在自动附带 poe2-data-bundle.zip 与 data-manifest.json 并写入 SHA256SUMS.txt（第 3 阶段 6/6 全部完成！）。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.24.0",
        date="2026-12-20",
        title={
            "tr": "Ayrı Ascendancy Sekmesi — Djinn Barya, Inscribed Ultimatum & Sanctum Relics",
            "en": "Dedicated Ascendancy Tab — Djinn Barya, Inscribed Ultimatum & Sanctum Relics",
            "zh": "独立升华标签页 — 巨灵巴里亚、铭刻通牒与圣物",
        },
        features={
            "tr": [
                "Ayrı Ascendancy Sekmesi (Build sekmesinin sağında): Djinn Barya (Trial of the Sekhemas), Inscribed Ultimatum (Trial of Chaos) ve Sanctum Relics için bağımsız arama ve analiz ekranı eklendi.",
                "10 Tek Tık Hazır Şablon: 2./3./4. Ascendancy Barya (Lv45+/2T, Lv60+/3T, Lv75+/4T — Zarokh), 2./3./4. Ascendancy Ultimatum (Lv38+/4T, Lv60+/7T, Lv75+/10T — Trialmaster), Ultimatum Kâr Farm (10T) ve 3 Relic şablonu (Honour Res, Max Honour, Farm).",
                "Area Level, Number of Trials & Ödül Filtreleri: Trade2 API'de güvenli iLvl/Fiyat/Anında Alım sorgusu atılır; dönen ilanlar istemci tarafında Min/Maks Area Level, Deneme Sayısı ve Ödül/İsim filtresiyle elenir ve En Ucuz / En Pahalı / En Yüksek iLvl / En Yeni / Tahmini Kâr (profit_desc) olarak sıralanır.",
                "Ascendancy İlerleme Takibi, Relic Kontrol Listesi & Risk/Kâr Analizi: Sağ panelde 1–8 puan için Sekhema/Chaos eşikleri, boss bilgileri, etkileşimli 7 maddelik Sekhema Relic kontrol listesi (%75 Honour Res cap dahil) ve seçili ilan için GÜVENLİ/DİKKAT/RİSKLİ değerlendirmesi + tahmini Exalted kâr hesabı.",
                "item_parser.py & stat_matcher.py Desteği: EN/TR pano ve Trade2 API'den Area Level, Number of Trials, Requires Sacrifice ve Reward ayrıştırma eklendi (Ctrl+D uyumlu).",
            ],
            "en": [
                "Dedicated Ascendancy Tab (next to Build): Standalone search & analysis view for Djinn Barya (Trial of the Sekhemas), Inscribed Ultimatum (Trial of Chaos), and Sanctum Relics.",
                "10 One-Click Presets: 2nd/3rd/4th Ascendancy Barya (Lv45+/2T, Lv60+/3T, Lv75+/4T — Zarokh), 2nd/3rd/4th Ultimatum (Lv38+/4T, Lv60+/7T, Lv75+/10T — Trialmaster), Ultimatum Profit Farm (10T), and 3 Relic presets (Honour Res, Max Honour, Farm).",
                "Area Level, Number of Trials & Reward Filters: Queries Trade2 using only verified keys (ilvl/price/instant), then filters client-side by Area Level, Trials count, and Reward/Name with sorting by Price, iLvl, Newest, and Estimated Profit.",
                "Progression Tracker, Relic Checklist & Risk/Profit Card: Tracks 1–8 Ascendancy points with Sekhema/Chaos bosses, interactive 7-item Sekhema Relic checklist (75% Honour Res cap), and per-listing SAFE/CAUTION/DANGER verdict + estimated profit in Exalted.",
                "Parser & Trade2 Support: Added EN/TR clipboard and Trade2 API parsing for Area Level, Number of Trials, Requires Sacrifice, and Reward.",
            ],
            "zh": [
                "独立升华标签页（位于 Build 右侧）：支持巨灵巴里亚（丝克玛试炼）、铭刻通牒（混沌试炼）与圣物的独立搜索与分析面板。",
                "10 个一键预设：2/3/4 升华巴里亚（Lv45+/2T、Lv60+/3T、Lv75+/4T）、2/3/4 升华通牒（Lv38+/4T、Lv60+/7T、Lv75+/10T）、通牒收益农场与 3 个圣物预设。",
                "区域等级、试炼次数与奖励过滤：仅使用合法 Trade2 查询键，并在本地按区域等级、试炼次数与奖励关键词过滤，支持按价格、物等、最新与预估收益排序。",
                "进度追踪、圣物清单与风险/收益卡片：展示 1–8 点升华路线与 Boss、7 项可勾选圣物清单（含 75% 荣誉抗性上限）以及选中物品的安全/注意/危险评级与崇高预估收益。",
                "解析与 Trade2 支持：新增中英文剪贴板与 Trade2 API 的区域等级、试炼次数、献祭与奖励解析。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.23.0",
        date="2026-12-20",
        title={
            "tr": "'#% reduced Attribute Requirements' Doğrudan Arama Desteği & TR/EN/ZH Anahtar Kelimeler",
            "en": "Direct '#% reduced Attribute Requirements' Search & TR/EN/ZH Aliases",
            "zh": "直接搜索“#% reduced Attribute Requirements”与三语别名支持",
        },
        features={
            "tr": [
                "Ters Kutuplu ('reduced') Özel Mod Desteği: PoE 2 Trade2 API'sinde negatif 'increased' olarak tutulan 'Attribute Requirements', 'Strength/Dexterity/Intelligence Requirement' ve 'Duration on you' modları artık Özel Affix / Mod Ara listesinde doğrudan '#% reduced ...' olarak en üstte görünüyor.",
                "Otomatik Negatif Dönüşüm: '#% reduced Attribute Requirements' seçip Min alanına '35' yazdığınızda Trade2'ye otomatik olarak 'max: -35' gönderilir (yani %35 ve üzeri azaltılmış gereksinim arar).",
                "Çok Dilli Arama Anahtarları: 'attribute requ', 'reduced attribute', 'gereksinim', 'azaltılmış' ve '属性需求' ile doğrudan bulunur.",
            ],
            "en": [
                "Inverted ('reduced') Custom Mod Aliases: Added intuitive '#% reduced ...' companion entries (invert=True) ahead of their 'increased' counterparts for Attribute/Strength/Dexterity/Intelligence Requirements and Duration-on-you mods.",
                "Automatic Negation: Picking '#% reduced Attribute Requirements' and entering Min=35 automatically sends Trade2 'max: -35' (35%+ reduced requirements).",
                "Multilingual Aliases: Searchable via 'attribute requ', 'reduced attribute', 'gereksinim', and '属性需求'.",
            ],
            "zh": [
                "反向（reduced）自定义词缀别名：为属性/力量/敏捷/智慧需求及自身持续时间等 Trade2 负值存储词缀新增直观的“#% reduced ...”条目并排在最前。",
                "自动取负转换：选择“#% reduced Attribute Requirements”并填写最小值 35，会自动向 Trade2 发送 max: -35。",
                "三语搜索关键词：支持通过 attribute requ、reduced attribute、gereksinim 与 属性需求 搜索。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.22.0",
        date="2026-12-19",
        title={
            "tr": "2.322 Gerçek PoE 2 Eşya Görseli & Çift El Silah İkinci El Gölgesi",
            "en": "2,322 Official PoE 2 Item Artworks & Two-Handed Offhand Ghost",
            "zh": "内置 2,322 件官方 PoE 2 装备图标与双手武器副手残影",
        },
        features={
            "tr": [
                "Bundled PoE 2 Taban & Eşsiz Eşya Görsel Kataloğu (data/base_icons.json): poe2db.tw üzerinden derlenen 1.810 temel eşya ve 512 eşsiz (Unique) eşyanın resmi görsel URL'leri uygulamaya gömüldü (yalnızca 242 KB). Panodan yapıştırdığınız silah, kask, zırh, eldiven, çizme, kemer, yüzük, kolye, kalkan, okluk, odak, şişe ve tılsımlar ilk açılıştan itibaren gerçek PoE 2 görselleriyle görünür.",
                "Çift El Silah Gölgesi (Offhand Ghost): Tıpkı PoE 2 oyun içi envanterinde olduğu gibi, ana elde çift el silah (Two Hand Sword/Axe/Mace, Bow, Crossbow, Quarterstaff, Staff, Talisman) varken ikinci el yuvası boşsa aynı silahın yarı saydam (%32 opaklık) gölgesi ikinci elde gösterilir. Yay + Okluk gibi ikinci el dolu olduğunda gölge kaybolur; boş yuvaya sağ/sol tıklama her zamanki gibi çalışır.",
                "Otomatik Önbellek İyileştirme: BaseIconResolver artık URL ve base64-çözülmüş PoECDN yollarını kontrol ederek Unique görsellerinin normal/Rare taban yuvalarını ezmesini kalıcı olarak engeller ve v1.20.0'daki kirlenmiş önbellek kayıtlarını ilk yüklemede otomatik temizler.",
            ],
            "en": [
                "Bundled PoE 2 Base & Unique Icon Catalog (data/base_icons.json): Embedded URLs for 1,810 base items and 512 Unique items indexed from poe2db.tw (only 242 KB). Clipboard-pasted weapons, helmets, body armours, gloves, boots, belts, rings, amulets, shields, quivers, foci, flasks, and charms now display official PoE 2 artwork right on first launch.",
                "Two-Handed Offhand Ghost Shadow: Just like PoE 2's in-game inventory, equipping a two-handed weapon (Two Hand Sword/Axe/Mace, Bow, Crossbow, Quarterstaff, Staff, Talisman) with an empty offhand renders a translucent (32% opacity) ghost copy of that same weapon in the offhand slot.",
                "Self-Healing Unique Icon Guard: BaseIconResolver now inspects both raw URLs and base64-decoded PoECDN paths so Unique skins never overwrite non-unique base arts, automatically healing pre-1.22.0 polluted cache entries on load.",
            ],
            "zh": [
                "内置 PoE 2 底材与暗金图标目录（data/base_icons.json）：仅 242 KB 即可覆盖来自 poe2db.tw 的 1,810 个基础底材与 512 个暗金物品官方图标 URL。首次启动粘贴装备即可显示真实 PoE 2 图片。",
                "双手武器副手残影：与 PoE 2 游戏内背包一致，主手装备双手武器且副手为空时，副手槽会显示同一武器的半透明残影（32% 不透明度）。",
                "自动修复暗金图标污染：BaseIconResolver 会校验 URL 与 base64 解码后的 PoECDN 路径，防止暗金外观覆盖普通/稀有底材，并在加载时自动清理旧缓存。",
            ],
        },
        fixes={
            "tr": [
                "poe.ninja UniqueArmour/UniqueFlask kategori adlarının boşluksuz gelmesi nedeniyle Unique görsellerinin taban (bases) önbelleğine yazılması düzeltildi.",
            ],
            "en": [
                "Fixed poe.ninja UniqueArmour/UniqueFlask category names matching without spaces so Unique icons never enter the bases cache.",
            ],
            "zh": [
                "修复 poe.ninja 暗金分类名缺少空格导致暗金图标写入底材缓存的问题。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.21.0",
        date="2026-12-19",
        title={
            "tr": "Gelişmiş Slot Bazlı Sıralama Seçenekleri & Anlık Yerel Sıralama",
            "en": "Expanded Slot-Aware Sort Options & Instant Client-Side Re-Sorting",
            "zh": "扩展按部位智能排序选项与即时本地重排",
        },
        features={
            "tr": [
                "Yükseltme Bul → Sırala (Özel Affix & Mevcut Eşya): Zırh/Eldiven/Kask/Çizme/Takı yuvalarında sadece 'En Ucuz Fiyat' ve 'En Yeni İlan' yerine 16+ bağlama özel PoE 2 sıralama seçeneği eklendi: En Pahalı Fiyat, En Güçlü (Bütçe İçi), Fiyat / Performans, Toplam Savunma, Zırh (Armour), Kaçınma (Evasion), Enerji Kalkanı (ES), Blok Şansı (kalkanlar), Maks. Can, Ele Direnç, Kaos Direnci, Ruh (Spirit), Özellik (Attr), Hareket Hızı (çizmeler), Rün Soketi, Eşya Seviyesi (iLvl) ve En Düşük Seviye Gereksinimi.",
                "Silah ve Büyücü Sıralamaları: Saldırı silahlarına Elemental DPS (eDPS), Saldırı Hızı (APS), Kritik Şans, +Skill ve Soket; Wand/Sceptre/Staff ve Focus'a Büyü Hasarı, Büyü Hızı, +Skill ve Spirit eklendi.",
                "Anlık Yerel Sıralama & Dinamik 'Ana Değer' Sütunu: Sıralama kutusu değiştirildiğinde ek API isteği atmadan mevcut liste anında yeniden sıralanır ve Özel Arama'da 'Ana Değer' sütunu seçilen metriği (örn. Ele Direnç, Maks. Can, Zırh, eDPS) doğrudan vurgular.",
                "Güvenli Trade2 Sunucu Eşlemesi: Trade2 API'ye her zaman geçerli sunucu sıralama anahtarları (price:asc, price:desc, indexed:desc, dps/pdps/edps:desc) gönderilir; bütçe içi metrik sıralamalarında HTTP 400 hatası riski olmadan en güçlü adaylar çekilir.",
            ],
            "en": [
                "Upgrade Finder → Sort (Custom Affix & Upgrade modes): Replaced the 2-option non-weapon list with 16+ slot-aware PoE 2 sort options: Highest Price, Strongest in Budget, Best Value (Score / Ex), Total Defence, Armour, Evasion, Energy Shield, Block Chance (shields), Max Life, Elemental Res, Chaos Res, Spirit, Attributes, Movement Speed (boots), Rune Sockets, Item Level (iLvl), and Lowest Req. Level.",
                "Weapon & Caster Sorts: Added Elemental DPS (eDPS), Attack Speed (APS), Crit Chance, +Skill Levels, and Rune Sockets for attack weapons; Spell Damage, Cast Speed, +Skill Levels, and Spirit for Wands/Sceptres/Staves/Foci.",
                "Instant Local Re-Sorting & Dynamic Primary Metric Column: Switching the sort dropdown immediately reorders currently displayed results without extra HTTP requests and updates the Primary Metric column in Custom mode to highlight the chosen stat.",
                "Safe Trade2 Server Sort Mapping: Only guaranteed-valid Trade2 sort keys (price:asc, price:desc, indexed:desc, dps/pdps/edps:desc) are sent to the API, avoiding HTTP 400 errors while pulling high-tier candidates inside your budget.",
            ],
            "zh": [
                "查找升级 → 排序（自定义词缀与升级模式）：将护甲/手套/头盔/鞋子/饰品部位原本仅有的 2 项排序扩展为 16+ 个按部位适配的 PoE 2 选项：最高价格、预算内综合最强、性价比、总防御、护甲、闪避、能量护盾、格挡率（盾牌）、最大生命、元素抗性、混沌抗性、精魂、全属性、移速（鞋子）、符文插槽、物品等级与最低等级要求。",
                "武器与法系排序：攻击武器新增元素 DPS、攻击速度、暴击率、技能等级与符文插槽；魔杖/权杖/法杖/法器新增法术伤害、施法速度、技能等级与精魂。",
                "即时本地重排与动态主数值列：切换排序下拉框时无需额外网络请求即可立即重排当前结果，并在自定义模式下突出显示所选属性。",
                "安全的 Trade2 服务端排序映射：始终仅向 API 发送合法排序键，避免 HTTP 400 错误并优先拉取预算内的高品质物品。",
            ],
        },
        fixes={
            "tr": [
                "Trade2 API yanıtından dönen sıralamanın price_asc dışındaki modlarda yerel fiyat sıralamasıyla ezilmesi düzeltildi.",
            ],
            "en": [
                "Fixed search_custom / search_upgrades blindly overriding Trade2 server ordering with local price sorting for non-price_asc modes.",
            ],
            "zh": [
                "修复非最低价格模式下本地按价格重排覆盖 Trade2 服务端排序的问题。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.20.0",
        date="2026-12-19",
        title={
            "tr": "PoE 2 Tarzı Paperdoll Görsel Yenilemesi & Otomatik Taban İkon Önbelleği",
            "en": "PoE 2 Authentic Paperdoll Visual Overhaul & Passive Base-Icon Cache",
            "zh": "PoE 2 风格角色装备栏视觉重制与被动底材图标缓存",
        },
        features={
            "tr": [
                "PoE 2 Uyumlu Koyu Obsidiyen & Antik Pirinç Paperdoll: Yükseltme Bul → Giydiğim Eşyalarım ekranı sıcak obsidiyen zemin, Gotik kemer, 8 köşeli Atlas pusula halkası, süslemeli bronz ayraç ve oyulmuş taş boş yuvalarla (noktalı çizgi olmadan) baştan tasarlandı.",
                "35 Sınıf İçin Çok Katmanlı Vektör Silüetler: Panodan yapıştırılan eşyalar artık tek tip çizgi yerine PoE 2 malzeme gölgelendirmeli (çelik, pirinç, deri, ahşap, kumaş) sınıf bazlı silüetlerle gösteriliyor: 1H/2H Kılıç, Balta, Topuz, Hançer, Pençe, Mızrak, Flail, Yay, Arbalet, Asa, Değnek, Sceptre, Tılsım, Tuzak, Kite/Tower/Buckler Kalkan, Okluk, Odak, Greathelm/Taç/Başlık, Zırh/Cübbe, Eldiven, Çizme, Kemer, Kolye, Yüzük, 3 farklı rünlü Tılsım ve köpüklü/parlak iksir şişeleri.",
                "Yenilenen Rün Soketleri, Durum Rozetleri & Set I/II Sekmeleri: Rün soketleri artık kılıç kabzasının üzerine binmeden alt metrik plakasının hemen üstünde sekizgen bronz yuvalarda (Soul Core için kehribar, Rün için buz mavisi, önbellekli socket_icons PNG desteğiyle) yer alıyor. Sağ üstte Corrupted (kızıl), Mirrored (camgöbeği) ve Sanctified (fildişi yıldız) rozetleri; pasif silah seti doluysa küçük altın nokta eklendi.",
                "Pasif PoECDN İkon Önbelleği (icon_resolver.py): Sıfır ek API isteğiyle, Trade2 ve poe.ninja yanıtlarından gelen gerçek eşya görselleri base_icons_index.json içinde atomik olarak saklanıp panodan yapıştırılan aynı taban/Unique eşyalarda otomatik gösteriliyor.",
            ],
            "en": [
                "Authentic PoE 2 Obsidian & Hammered-Brass Paperdoll: Redesigned Upgrade Finder → Equipped Gear with a warm forged-obsidian sanctuary backdrop, Gothic pointed arch, faint 8-point Atlas compass ring, ornamental bronze divider, and chiseled recessed stone empty slots (replacing dashed wireframes).",
                "35 Multi-Layer Painterly Class Silhouettes: Clipboard-pasted items now render with 4-pass material-shaded QPainter art (steel, bronze, leather, wood, cloth) across all PoE 2 classes: 1H/2H Swords, Axes, Maces, Daggers, Claws, Spears, Flails, Bows, Crossbows, Staves, Wands, Sceptres, Talismans, Traps, Kite/Tower/Buckler Shields, Quivers, Foci, Greathelm/Circlet/Hood, Cuirass/Robe, Gauntlets, Greaves, Belt, Amulet, Ring, 3 engraved Charms, and glowing Life/Mana flasks.",
                "Carved Rune Sockets, Status Micro-Badges & Docked I/II Tabs: Rune sockets sit cleanly inside octagonal bronze housings above the obsidian metric plaque (never overlapping weapon crossguards), with cyan Rune / amber Soul Core glints and cached socket_icons PNG support. Added Corrupted, Mirrored, and Sanctified badges, plus an amber pip on populated inactive weapon sets.",
                "Passive PoECDN Base-Icon Cache (icon_resolver.py): Zero extra HTTP requests — passively records PoECDN icon URLs seen in Trade2 and poe.ninja responses into an atomic base_icons_index.json cache so clipboard-pasted items show real PoE 2 art whenever that Unique or base type has been observed.",
            ],
            "zh": [
                "PoE 2 风格暗黑曜石与古铜装备栏重制：重绘“查找升级 → 已穿戴装备”面板，采用暖调曜石圣殿背景、哥特尖拱、八向阿特拉斯罗盘环、古铜分隔饰条与凿刻石槽空位（移除虚线框）。",
                "35 类多层材质绘制轮廓：剪贴板粘贴的装备现按 PoE 2 类别展示四步材质着色 QPainter 图标（钢、古铜、皮革、木、布料）：单/双手剑、斧、锤、匕首、爪、长矛、连枷、弓、弩、法杖、魔杖、权杖、护符武器、陷阱、风筝/塔/圆盾、箭袋、法器、巨盔/头环/兜帽、胸甲/长袍、护手、护胫、腰带、项链、戒指、3 种铭文护身符以及带液面高光的红蓝药剂。",
                "铭刻符文插槽、状态徽章与停靠式 I/II 武器切换页签：符文插槽改为位于底部数值牌上方的八角古铜槽（不再遮挡剑格），支持符文青光/灵魂核心琥珀光及缓存 socket_icons PNG；新增已腐化、镜像、圣化徽章与未激活武器组有装备的金色提示点。",
                "被动 PoECDN 底材图标缓存（icon_resolver.py）：零额外网络请求，被动记录 Trade2 与 poe.ninja 响应中出现的图标 URL 至原子写入的 base_icons_index.json，使剪贴板粘贴的同底材/暗金装备自动显示真实 PoE 2 图标。",
            ],
        },
        fixes={
            "tr": [
                "Dar Tılsım 1–3 yuvalarındaki seviye rozeti kesilmesi ('Lv...' → '45'/'55') ve sol çizme perspektif çizimi düzeltildi.",
                "Rün soketi Soul Core kontrolünde ItemMod.clean_text / raw_text okuma hatası giderildi.",
            ],
            "en": [
                "Fixed metric plaque truncation on narrow Charm 1–3 slots ('Lv...' → clean level number) and left greave mirrored contour.",
                "Fixed Soul Core rune detection to use ItemMod.clean_text / raw_text safely.",
            ],
            "zh": [
                "修复窄护身符槽位数值截断（“Lv...”改为清晰等级数字）与左护胫镜像轮廓。",
                "修复灵魂核心符文检测，安全读取 ItemMod.clean_text / raw_text。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.19.0",
        date="2026-12-19",
        title={
            "tr": "Zengin Mini-HUD, Ange Flip & ROI, Hızlı Kılavuz, Dump Triage, Canlı Fırsat Takibi & .filter Yamalayıcı",
            "en": "Rich Mini-HUD, Ange Flip & ROI, Cheat Sheet, Dump Triage, Live Watcher & Safe .filter Patcher",
            "zh": "增强 Mini-HUD、Ange 套利与 ROI、速查手册、Dump 分拣、实时监控与安全 .filter 补丁",
        },
        features={
            "tr": [
                "Zengin Tıklanabilir Mini-HUD (IngameDockWidget): Alt telemetri şeridine 1 Div = X Ex, 1 C = X Ex, bölge/harita sayacı (Harita / Sığınak / Kasaba / Beklemede), Harita/sa, HO %, kırmızı uyarılı ☠ Ölüm sayacı, son satış + Div/sa, Build Cap durumu (✓ Cap / ⚠ Direnç), Watcher bildirim rozeti (⚡ N) ve üst çubukta ? Hızlı Kılavuz butonu eklendi. Her çip ilgili sekmeyi açar; Ayarlar'dan tek tek açılıp kapatılabilir.",
                "Ange Flip & ROI Hesaplayıcı (Piyasa → Ange Flip & ROI): Doğrudan ve 2 adımlı (Ex/Div/Chaos) en iyi dönüşüm rotası bulucu, manuel Gold maliyeti & ROI / Ex per 10k Gold hesaplayıcı ve mid-price tahmini rozetli yönlü Flip Radarı.",
                "Çevrimdışı PoE 2 1.0 Hızlı Kılavuz & Sözlük (?): Act 1–6 ve kalıcı ödül özeti (The Hideaway / All That Remains, -%60 Ele Res, %0 Chaos cezası), 8 Pinnacle/endgame boss, Exalt/Omen/Forgemark/Uncut Gem craft rehberi ve 16 rozet/terim sözlüğü (TR/EN/ZH).",
                "Quad Dump-Tab Triage & ToS-Uyumlu Canlı Fırsat Takibi (Dükkanım): Önbellekli verilerle sıfır ek API isteğiyle Gold / Blue / Dim tıklanabilir-geçirgen (click-through) Quad 24×24 işaretleme; ayrıca varsayılan KAPALI, >=45 sn aralıklı, HTTP 403/429'da otomatik duraklayan ve asla otomatik alım/ışınlanma yapmayan Live Search Watcher.",
                "Güvenli .filter Yamalayıcı (RegEx → .filter): Orijinal .filter dosyasını asla değiştirmeyen, atomik os.replace() ile *_PoE2Exalt.filter kopyası üreten, idempotent yeniden yamalayan S/A-tier ve aktif Build taban vurgulayıcısı.",
            ],
            "en": [
                "Rich Clickable Mini-HUD (IngameDockWidget): Added 1 Div = X Ex, 1 C = X Ex, zone/map timer (Map / Hideout / Town / Idle), Maps/hr, HO %, alert-tinted ☠ Deaths counter, last sale + Div/hr, Build Cap status (✓ Cap / ⚠ Res), Watcher hits badge (⚡ N), and top-bar ? Cheat Sheet button. Each chip jumps to its tab and is individually toggleable in Settings.",
                "Ange Flip & ROI Calculator (Market → Ange Flip & ROI): Direct vs 2-hop (Ex/Div/Chaos) best conversion route finder, manual Gold fee / ROI % / Ex per 10k Gold calculator, and directional Flip Radar clearly labeled as estimated (mid-price).",
                "Offline PoE 2 1.0 Pocket Cheat Sheet & Glossary (?): Acts 1–6 permanent reward summary (The Hideaway / All That Remains, -60% Ele Res, 0% Chaos penalty), 8 Pinnacle/endgame bosses, Exalt/Omen/Forgemark/Uncut Gem crafting reference, and 16-term badge glossary (TR/EN/ZH).",
                "Quad Dump-Tab Triage & ToS-Safe Live Search Watcher (My Shop): Zero extra API calls Gold / Blue / Dim click-through Quad 24×24 overlay triage from cached data; plus default-OFF Live Search Watcher (>=45s poll clamp, auto-pause on HTTP 403/429, explicit click-only actions).",
                "Safe .filter Patcher (RegEx → .filter): Never modifies the source file; atomically writes an idempotent *_PoE2Exalt.filter copy via os.replace() with S/A-tier currency rules and optional active Build base highlights.",
            ],
            "zh": [
                "增强可点击 Mini-HUD（IngameDockWidget）：底部新增 1 Div = X Ex、1 C = X Ex、区域/地图计时（地图/藏身处/城镇/待机）、图/时、藏身处占比、红警 ☠ 死亡计数、最新成交与神/时、构筑抗性达标状态、监控命中徽章（⚡ N）以及顶部 ? 速查按钮；每个标签均可点击直达对应页面并在设置中单独开关。",
                "Ange 套利与 ROI 计算器（市集 → Ange 套利 & ROI）：直连/两跳（Ex/Div/Chaos）最优兑换路线、手动金币手续费 / ROI % / 每万金币收益计算器，以及清晰标注估算值（中间价）的方向性套利雷达。",
                "离线 PoE 2 1.0 速查手册与术语表（?）：第 1–6 幕永久奖励速查（The Hideaway / All That Remains、-60% 元素抗性与 0% 混沌惩罚）、8 位终局 Boss、崇高/预兆/锻印/宝石制作速查与 16 条徽章术语表（TR/EN/ZH）。",
                "四倍页 Dump 分拣与合规实时监控（我的商店）：零额外 API 请求的 Gold / Blue / Dim 穿透高亮分拣；以及默认关闭、>=45 秒轮询限制、HTTP 403/429 自动暂停且仅支持手动点击操作的实时捡漏监控。",
                "安全 .filter 补丁工具（正则 → .filter）：绝不覆盖原文件，使用 os.replace() 原子写入幂等更新的 *_PoE2Exalt.filter 副本，包含 S/A 级高价值规则与可选当前构筑底材高亮。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.18.0",
        date="2026-12-19",
        title={
            "tr": "Oturum Takibi, Build Profili & PoB2, Satış Defteri, Craft EV & Veri Yenileme",
            "en": "Session Tracker, Build Profile & PoB2, Profit Ledger, Craft EV & Data Refresh",
            "zh": "刷图会话追踪、构筑配置与PoB2导入、利润账本、制作EV与数据更新",
        },
        features={
            "tr": [
                "Client.txt Oturum Takibi & Mini-HUD: Artımlı bayt takipli ClientLogTailer (dosya döndürme/kesme korumalı), portal geri dönüşünde çift saymayan Harita/sa, Div/sa, Hideout % ve Ölüm takibi ile Mini Çubukta canlı HUD çipleri (1 Div = X Ex, Harita süresi, son satış). Act 5/6 gerçek kasaba adları (The Hideaway / All That Remains) doğrulandı.",
                "Build Profili, 6 Başlangıç Şablonu & PoB2 / .build İçe Aktarma: Deadeye Lightning, Titan Slam, Witch Minions, Stormweaver ES, Invoker Crit ve Özel şablonlar (RegEx & Yükseltme Bul'a tek tık uygula); URL-safe base64+zlib PoB2 / JSON .build içe aktarma, 3 silah seti, -%60 Ele Res cezası (Chaos cezasız), overlay üzerinde 1 satır Cap Break / Req Fail / Spirit çipi ve cap-duyarlı yükseltme puanlaması.",
                "Satış Defteri (Profit Ledger) & İçerik Parmak İzi: Dükkanım içinde İlanlar / Satış Defteri alt sekmeleri; SHA-256 içerik parmak izi sayesinde yeniden fiyatlandırılan ilanlar yanlışlıkla satıldı sayılmaz, 500 satışa kadar saklanır, Bugün/7g/Lig geliri ve düzenlenebilir Craft Maliyeti (Ex) ile gerçek Net Kâr hesaplanır.",
                "PoE 2 1.0 Craft EV & Waystone/Tablet Notlama: Dürüst tahmini (Est./?) mod havuzlarıyla Normal/Greater (35+)/Perfect (50+) Exalt & Omen EV karşılaştırması (kaldırılan Homogenising Exaltation yok), Chaos/Annul/Vaal yıkıcı uyarılar, Forgemark iLv ≤ 35 uyarısı ve T1–14 sustain vs T15–16 juice + Nexus 4-mod değerlendirmesi.",
                "Veri Altyapısı & Dokümantasyon: Trade2 API yenilemesi artık 10 grubu (fractured, desecrated, rune, enchant, crafted, sanctum dahil) mevcut ID/kapsamları koruyarak ve reduced/less negate tespitiyle işler; TR mod haritası 399 → 436 doğrulanmış moda genişletildi, TH/JP/KR/TW origin etiketleri eklendi, README TR/EN/ZH v1.18.0'a güncellendi.",
            ],
            "en": [
                "Client.txt Session Tracker & Mini-HUD: Incremental byte-offset ClientLogTailer (rotation/truncation safe) with portal re-entry guard tracking Maps/hr, Div/hr, Hideout %, Deaths, and live Mini Bar HUD chips (Div rate, map timer, last sale). Verified PoE 2 1.0 Act 5/6 towns (The Hideaway / All That Remains).",
                "Build Profile, 6 Starter Presets & PoB2 / .build Import: Deadeye Lightning, Titan Slam, Witch Minions, Stormweaver ES, Invoker Crit, and Custom presets (1-click apply to RegEx & Upgrade Finder); PoB2 base64+zlib XML & .build JSON importer, 3 weapon sets, -60% Ele Res penalty (0% Chaos penalty), 1-line overlay Cap Break / Req Fail / Spirit verdict chip, and cap-aware upgrade scoring.",
                "Trade Profit Ledger & Content Fingerprinting: New Listings / Profit Ledger sub-tabs inside My Shop; SHA-256 content fingerprints prevent repriced/moved listings from falsely logging as sold, 500-sale retention, Today/7d/League totals, and editable Craft Cost (Ex) for true Net Profit.",
                "PoE 2 1.0 Craft EV & Waystone/Tablet Grading: Honest estimated (Est./?) mod-pool EV options comparing Normal/Greater (35+)/Perfect (50+) Exalt + Omens (no removed Homogenising Exaltation), destructive warnings on Chaos/Annul/Vaal, Forgemark iLv ≤ 35 warning, and T1–14 sustain vs T15–16 juice + 4-mod Nexus grading.",
                "Data Foundation & Docs: Trade2 refresh now ingests 10 groups (adding fractured, desecrated, rune, enchant, crafted, sanctum) while preserving existing IDs/scopes and detecting reduced/less negation; expanded TR verified mods 399 → 436, added TH/JP/KR/TW origin tags, and synced TR/EN/ZH READMEs to v1.18.0.",
            ],
            "zh": [
                "Client.txt 会话追踪与快捷条 Mini-HUD：增量字节偏移日志监听（兼容截断/轮转），传送门重入不重复计数，实时统计图/时、神圣/时、藏身处占比与死亡次数，并在快捷条显示汇率、当前地图计时与最新成交。已验证 PoE 2 1.0 第5/6幕城镇（The Hideaway / All That Remains）。",
                "构筑配置、6套预设与 PoB2 / .build 导入：内置 Deadeye Lightning、Titan Slam、Witch Minions、Stormweaver ES、Invoker Crit 与自定义预设（一键同步正则与装备提升）；支持 PoB2 分享码与 .build 文件导入、3套武器组、-60% 元素抗性惩罚（混沌无惩罚）、悬浮窗单行抗性/属性/精魂预警及抗性感知评分。",
                "交易利润账本与内容指纹去重：我的商店新增「挂单 / 利润账本」切换；SHA-256 内容指纹防止改价/移动误记为售出，历史容量扩至 500 笔，提供今日/近7天/赛季统计及可编辑制作成本（Ex）计算净利润。",
                "PoE 2 1.0 制作 EV 与引路石/石板评级：诚实标注（Est./?）估算词缀池，对比普通/高阶(35+)/完美(50+)崇高石与预兆（已排除移除的 Homogenising Exaltation）；新增混沌/剥离/瓦尔高危警示、Forgemark iLv≤35 提醒及 T1–14 续航/T15–16 收益/枢纽 4 词缀评级。",
                "数据基础与文档同步：Trade2 刷新扩展至 10 个词缀组（含 fractured/desecrated/rune/enchant/crafted/sanctum），保留既有 ID/作用域并增强 reduced/less 反向词缀识别；TR 词缀库扩至 436 条，补充 TH/JP/KR/TW 来源标签，并更新 TR/EN/ZH 三语 README。",
            ],
        },
        fixes={
            "tr": [
                "Build cap/req doğrulama çipinin Waystone ve Currency gibi ekipman dışı eşyalarda görünmesi düzeltildi.",
                "Build profili değiştiğinde seçili aktif şablonun config.json dosyasına kalıcı kaydedilmesi sağlandı.",
            ],
            "en": [
                "Fixed the build cap/req verdict chip showing on non-gear items (Waystones, Currency) when no chips were produced.",
                "Persisted active_build_preset to config.json whenever the build profile changes.",
            ],
            "zh": [
                "修复构筑抗性/需求提示条在异界石、通货等非装备物品上误显示的问题。",
                "修复构筑配置变更时未将 active_build_preset 持久化至 config.json 的问题。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.17.0",
        date="2026-12-19",
        title={
            "tr": "Eşya Derecelendirme, D4 Kıyas, Stash Isı Haritası, RegEx Oluşturucu & Hızlı Yanıtlar",
            "en": "Item Grading, D4 Compare, Stash Heatmap, RegEx Builder & Quick Replies",
            "zh": "物品评级、D4对比、仓库热力图、正则生成器与快捷回复",
        },
        features={
            "tr": [
                "Anlık Eşya Derecelendirme & Karar Rozeti (Ctrl+D): T1/T2 mod roll kalitesi, açık Prefix/Suffix yuvası ve piyasa değerine göre S/A/B/C/Çöp rozeti ile TUT / SAT / CRAFT / AYRIŞTIR önerisi, ★T1 Hero Mod Spotlight ve Divine ROI göstergesi (Corrupted/Sanctified eşyalarda otomatik gizlenir).",
                "Diablo IV Tarzı Giyili Ekipman Kıyası (▲/▼): Giyili eşya yuvasıyla sıfır ek API isteğiyle anlık Can, DPS/Savunma, Direnç, Hareket Hızı, Spirit ve Skor karşılaştırma şeridi; hover önizleme penceresinde T1 explicit modlara altın ★ vurgusu.",
                "Tam Sekme Stash Isı Haritası & Akıllı İndirim Merdiveni: Aktif Merchant/Stash sekmesindeki tüm ilanları oyun üstünde renklendirir (Kırmızı: ucuz/artır, Yeşil: ideal, Mor: pahalı/bayat, Altın: seçili), Quad (24×24) otomatik geçer; tek tık İndirim Merdiveni 24/48/72sa kademeli indirim ve değerli eşya koruması önerir.",
                "Waystone Tehlike Rozetleri & 250 Karakterlik EN/TR RegEx Sekmesi: PoE 2 1.0 uyumlu -Maks. Direnç / Ele Pen (Kritik), lanet/recovery (Tehlike) ve Nexus 4+ Mod rozetleri; 28 hazır çip ve canlı 250 karakter sayacıyla yeni RegEx sekmesi.",
                "Jackpot Uyarıları & Hızlı Sohbet Yanıtları (ToS Onaylı): Orta/Yüksek değer eşiğinde çerçeve nabız parlaması ve ek bağımlılıksız winsound sesli uyarı; Ayarlar'dan isteğe bağlı açılan (varsayılan KAPALI) tek-tık tek-mesaj hızlı yanıt şeridi.",
            ],
            "en": [
                "Instant Item Grading & Verdict Badges (Ctrl+D): S/A/B/C/Trash tier badge + KEEP / SELL / CRAFT / DISENCHANT verdict scored from mod tiers, roll percentiles, open affixes, and market value, plus ★T1 Hero Mod Spotlight and Divine ROI note (auto-hidden on Corrupted/Sanctified items).",
                "Diablo IV-Style Equipped Gear Comparison (▲/▼): Zero extra API calls — inline delta strip comparing hovered items against your equipped slot (Life, DPS/Defence, Res, Move Speed, Spirit, Score) and gold ★ prefix on T1 explicit mods in hover previews.",
                "Full-Tab Stash Value Heatmap & Smart Repricing Ladder: Color-codes every listing on your active Merchant/Stash tab in-game (Red: raise now, Green: fair, Purple: high/stale, pulsing Gold: selected) with automatic Quad (24×24) switching, plus 24/48/72h markdown ladder with chase-item protection.",
                "Waystone Danger Badges & 250-Char EN/TR RegEx Builder Tab: PoE 2 1.0 accurate Critical (-Max Res / Ele Pen), Danger (curses/recovery), and Nexus-Ready (4+ mods) pills; new RegEx tab with 28 chips, EN/TR client toggle, and live 250-char guard.",
                "Jackpot Alerts & Opt-In Quick Replies (ToS-Safe): Hero-card border pulse and zero-dependency winsound chime for mid/high value items; optional Quick-Reply strip in Mini Bar (strictly OFF by default, 1 click = 1 chat message).",
            ],
            "zh": [
                "即时物品评级与处理建议 (Ctrl+D)：基于词缀阶级、数值百分比、空余前后缀与市价给出 S/A/B/C/垃圾 评级及「保留 / 出售 / 制作 / 分解」建议，并显示 ★T1 亮点词缀与神圣石回报提示（已腐化/圣化自动隐藏）。",
                "暗黑4风格已穿戴对比 (▲/▼)：零额外 API 请求，在悬浮窗内直接对比生命、DPS/防御、抗性、移速、精魂与综合评分；悬停预览中的 T1 词缀添加金色 ★ 标记。",
                "整页仓库价值热力图与智能调价阶梯：在游戏内为当前商店/仓库页的所有挂单着色（红：偏低待涨，绿：合理，紫：偏高/滞销，金色闪烁：当前选中），自动适配 Quad (24×24) 大仓库；支持 24/48/72 小时阶梯降价与极品保护。",
                "引路石危险角标与 250 字符 EN/TR 正则生成器：符合 PoE 2 1.0 机制的致命（-上限抗性/元素穿透）、危险（诅咒/回复）及枢纽 4+ 词缀标记；新增正则标签页，内置 28 个快捷选项、EN/TR 切换与 250 字符实时监测。",
                "高价值提醒与可选快捷回复（符合 ToS）：中/高阈值边框脉冲闪烁与无依赖 winsound 提示音；快捷工具条新增可选聊天回复条（默认关闭，每次点击仅发送 1 条消息）。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.16.0",
        date="2026-12-19",
        title={
            "tr": "Rarity & Mod Eşleşme Hatası Düzeltmesi",
            "en": "Fix Rarity & Duplicate Stat Matching",
            "zh": "修复掉落稀有度与重复词缀匹配错误",
        },
        features={
            "tr": [
                "Kask, yüzük, kolye, çizme gibi ekipmanlarda '#% increased Rarity of Items found' modunun yanlışlıkla Waystone/Harita statı (explicit.stat_2306002879) ile eşleşip 0 sonuç döndürme hatası giderildi; artık doğru ekipman statı (explicit.stat_3917489142) seçiliyor.",
                "Aynı eşyada hem Ön Ek (Prefix) hem Son Ek (Suffix) olarak gelen aynı stat (örn. 16% + 17% Rarity = 33% P+S) Trade2 API ile uyumlu tek bir toplam satırda birleştirildi.",
                "Çakışan stat eşleşmeleri iyileştirildi: Waystone/ekipman ayrımı, Wand/Staff/Focus büyü hasarı ayrımı, Spirit (explicit.stat_3981240776), Charm Slot ve dummy kayıt filtrelemesi.",
            ],
            "en": [
                "Fixed '#% increased Rarity of Items found' on Helmets, Rings, Amulets, Boots, etc. wrongly matching the Waystone/Map stat (explicit.stat_2306002879) and returning 0 results; it now correctly uses equipment Rarity (explicit.stat_3917489142).",
                "Merged duplicate explicit mods sharing the same Trade2 stat ID (e.g., Prefix 16% + Suffix 17% Rarity → 33% P+S) into one combined filter row matching GGG Trade2 indexing.",
                "Improved disambiguation across map vs equipment stats, Wand/Staff/Foci spell damage mods, Spirit (explicit.stat_3981240776), Charm Slots, and dummy entries.",
            ],
            "zh": [
                "修复头盔、戒指、项链、靴子等装备上的 '#% increased Rarity of Items found' 误匹配为异界石/地图词缀（explicit.stat_2306002879）导致搜不到结果的错误，现已正确使用装备稀有度（explicit.stat_3917489142）。",
                "将同装备上共享同一 Trade2 词缀 ID 的前缀与后缀合并为单行总计（例如 16% + 17% 稀有度 → 33% P+S），与 GGG Trade2 索引一致。",
                "改进地图/装备词缀区分、法杖/长杖/聚能器法术伤害词缀、精魂（explicit.stat_3981240776）、护符槽及占位符条目优先级。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.15.0",
        date="2026-12-19",
        title={
            "tr": "Dükkanım'da Seçili Eşyayı Oyun İçinde Vurgulama",
            "en": "In-Game Merchant / Stash Item Highlight",
            "zh": "商店列表中选中物品游戏内高亮定位",
        },
        features={
            "tr": [
                "Dükkanım (Satış Takibi) tablosundan bir eşya seçtiğinizde, eşyanın oyun içi Merchant / Stash sekmesindeki tam konumu (stash x/y ve genişlik/yükseklik w×h) tıklama geçirgen (click-through) parlak altın çerçeve ve rozetle işaretlenir.",
                "'Oyunda Göster' aç/kapat butonu ve 'Grid Ayarla' kalibrasyon çerçevesi eklendi; 12×12 (normal/Merchant) veya 24×24 (Quad) ızgara konumu bir kez ayarlanıp config.json içinde saklanır.",
                "Trade2 API yanıtlarından eşyanın hücre boyutları (grid_w, grid_h) okunarak 2×1 kemer, 2×3 zırh gibi eşyalar tam ölçüsünde çerçevelenir.",
            ],
            "en": [
                "Selecting a listing in the My Shop table now highlights its exact slot (stash x/y and item w×h) inside your in-game Merchant / Stash tab using a click-through glowing gold frame and coordinate badge.",
                "Added 'Highlight' toggle and 'Align Grid' calibration frame supporting 12×12 and 24×24 (Quad) tabs, saved persistently in config.json.",
                "Parsed item grid dimensions (grid_w, grid_h) from Trade2 API responses so multi-cell items (e.g., 2×1 belts, 2×3 body armours) match their true size.",
            ],
            "zh": [
                "在「我的商店」列表中选中挂单物品时，会在游戏内 Merchant / 仓库页中以可穿透的金色高亮框与坐标角标标出其准确位置（x/y 与 w×h 尺寸）。",
                "新增「游戏内高亮」开关与「校准网格」对齐框，支持 12×12 与 24×24（大仓库）网格并永久保存至 config.json。",
                "解析 Trade2 API 返回的物品格位宽高（grid_w, grid_h），多格装备（如 2×1 腰带、2×3 胸甲）按实际尺寸精确框选。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.14.0",
        date="2026-12-19",
        title={
            "tr": "Trade2 Filtre Düzeltmeleri, UI/UX İyileştirmeleri ve Kararlılık Güncellemesi",
            "en": "Trade2 Filter Fixes, UI/UX Polish & Runtime Safety Update",
            "zh": "Trade2 筛选修复、界面体验优化与稳定性更新",
        },
        features={
            "tr": [
                "Ekipman sınıfına göre akıllı sıralama: Zırh/Takı/Mücevher gibi saldırı silahı olmayan sınıflarda DPS/pDPS sıralama seçenekleri gizlenir ve varsayılan olarak fiyata göre sıralanır; özel arama modunda Maks. Lv ayarı artık Ayarlar'daki karakter seviyesini sessizce değiştirmez.",
                "34 eşya sınıfı, [STAT] filtre satırları ve hızlı istatistik çipleri TR/EN/ZH dillerinde yerelleştirildi; arayüz alt sınır yüksekliği küçültülerek 1280×720 ekranlara rahat sığacak hale getirildi ve durum banner renkleri düzeltildi.",
                "İndirme paketlemesine (`package-data`) tüm `data/client_maps/*.json` dil haritaları dahil edildi.",
            ],
            "en": [
                "Class-aware sorting: DPS/pDPS sort options are hidden on non-weapon classes (armour, jewellery, jewels, flasks) and fall back to price ascending; custom-search max level no longer silently mutates Settings character level.",
                "Localized all 34 item classes, `[STAT]` filter rows, and quick-stat chips across TR/EN/ZH; tightened Dashboard height to fit 1280×720 laptops and fixed overlay status banner colors & dynamic header drag zone.",
                "Added `data/client_maps/*.json` to `pyproject.toml` `package-data` so wheel/sdist installs include all 10 client language maps.",
            ],
            "zh": [
                "按装备类别智能排序：护甲、饰品、珠宝等非武器类别自动隐藏 DPS/pDPS 排序并默认按价格升序；自定义搜索的最高等级不再静默修改设置页的角色等级。",
                "补全 34 个物品类别、`[STAT]` 筛选行与快捷词缀按钮的 TR/EN/ZH 本地化；优化面板最小高度以适配 1280×720 屏幕，并修复悬浮窗状态栏配色与顶部拖动区域。",
                "在 `pyproject.toml` 的 `package-data` 中补充 `data/client_maps/*.json`，确保源码/wheel 安装包含全部 10 种客户端语言映射。",
            ],
        },
        fixes={
            "tr": [
                "Trade2 `HTTP 400: Invalid filter: armour/evasion` hatası giderildi: filtre anahtarları `ar`/`ev` olarak eşlendi ve tam sayıya yuvarlandı; `min > max` doğrulaması, boş `stats` bloğunun kaldırılması ve `corrupted`/`jewel` düzeltmeleri eklendi.",
                "Çok satırlı `Requirements:` bloklarının çevirisi, TR/FR sözlüklerindeki ters/bozuk kayıtlar (`reduced`↔`increased`, noktasız `ı`, `Jewel`→`Jewels`), virgüllü ondalık sayılar, aralık (`5-10%`) ayrıştırması ve `Client.txt` Türkçe `SIĞINAK` / `bölgesine girdiniz.` algılaması düzeltildi.",
                "Çalışma zamanı güvenliği: `Ctrl+D`/`Ctrl+Alt+D` kopyalama başarısızsa eski pano açılmaz, Trade2 sonucu artık doğru geçmiş kaydını günceller, `config.json`/önbellek yazımları atomik (`os.replace`) hale getirildi, `Ctrl+D` düzen sıfırlama overlay/dock konumunu korur, kapanışta `QThreadPool` beklenir ve F5 sohbet komutu görsel/dosya panosunu silmez.",
                "Ağ ve güncelleyici dayanıklılığı: Trade2 HTML/bozuk JSON ve sayısal olmayan fiyat/stash alanları güvenle yakalanır, `EconomyClient` iş parçacığı güvenli hale getirildi ve `HTTP 429 Retry-After` desteği eklendi, güncelleyici ön-sürüm karşılaştırması ve SHA-256 doğrulama sıkılaştırıldı.",
            ],
            "en": [
                "Fixed `HTTP 400: Invalid filter: armour/evasion` by mapping to `ar`/`ev` integer equipment filters, whitelisting valid keys, validating `min > max`, omitting empty `stats`, and fixing `corrupted`/`jewel` query handling.",
                "Fixed multi-line `Requirements:` translation across non-English locales, corrupted/inverted entries in `tr.json` and `fr.json` (dotless-`ı`, `reduced`↔`increased`, `Jewel`→`Jewels`), comma-decimal & hyphen-range parsing, and Turkish `Client.txt` (`SIĞINAK`, `bölgesine girdiniz.`, false `map_sunken_town_01` town match).",
                "Hardened runtime safety: guard `_copied` on `Ctrl+D`/`Ctrl+Alt+D`, match Trade2 history updates by entry ID instead of index `0`, atomic temp-file + `os.replace()` saves for config/caches/gear/snapshots, preserve `overlay`/`dock_pos` on dashboard reset, await `QThreadPool` on shutdown, protect non-text clipboards on F5, release Win keys, and warn on UIPI `SendInput` failure.",
                "Improved network & updater resilience: guarded Trade2/ShopTracker JSON & numeric parsing against HTML 200 responses, made `EconomyClient`/`Trade2Client`/`StatMatcher` thread-safe with HTTP 429 `Retry-After` handling, fixed SemVer prerelease ordering in `updater.py`, validated release JSON, and fail-closed on missing SHA-256.",
            ],
            "zh": [
                "修复 Trade2 `HTTP 400: Invalid filter: armour/evasion`：将筛选键修正为整数型 `ar`/`ev`，加入白名单与 `min > max` 校验，移除空 `stats` 块并修复 `corrupted`/`jewel` 查询。",
                "修复多行 `Requirements:` 翻译、`tr.json`/`fr.json` 词典异常（无点 `ı`、`reduced`↔`increased`、`Jewel`→`Jewels`）、逗号小数与区间（`5-10%`）解析，以及 `Client.txt` 土耳其语 `SIĞINAK` 区域识别。",
                "增强运行时安全性：检查 `Ctrl+D`/`Ctrl+Alt+D` 复制结果防止读取旧剪贴板，按条目 ID 更新历史价格，配置与缓存改为原子写入（`os.replace`），重置面板时保留悬浮窗/停靠栏位置，退出前等待后台线程池，保护 F5 时的非文本剪贴板，释放 Win 键并提示 UIPI 拦截。",
                "提升网络与更新器稳定性：防止 Trade2/ShopTracker 在返回 HTML 或异常字段时崩溃，为 `EconomyClient`/`Trade2Client`/`StatMatcher` 加锁并支持 HTTP 429 `Retry-After`，修复预发布版本比较并强制校验 SHA-256。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.13.0",
        date="2026-12-19",
        title={
            "tr": "Ctrl+D Overlay Pencere Konumunu Hatırlama",
            "en": "Remember Ctrl+D Overlay Window Position",
            "zh": "记住 Ctrl+D 查价悬浮窗上次位置",
        },
        features={
            "tr": [
                "Ctrl+D fiyat penceresi sürüklendiği (veya sol/üst kenardan yeniden boyutlandırıldığı) son konumu otomatik olarak config.json içinde saklar ve sonraki açılışlarda aynı yerde açılır.",
                "Monitör değişikliğinde pencerenin ekran dışında kaybolmaması için kayıtlı konum geçerli ekran sınırları içine güvenle hizalanır; üst çubuktaki ↺ (Düzeni Sıfırla) butonu konumu da sıfırlar.",
            ],
            "en": [
                "The Ctrl+D overlay window now saves its last dragged position (and top/left edge resize position) into config.json and reopens in the exact same spot.",
                "Saved positions are safely clamped to the active screen bounds so the window never opens off-screen after monitor changes; clicking ↺ resets the position too.",
            ],
            "zh": [
                "Ctrl+D 查价悬浮窗现会自动保存上次拖动（或从左/上边缘调整大小）的位置至 config.json，下次打开时恢复原位。",
                "若更换显示器，位置会自动限制在可见屏幕范围内；点击右上角 ↺ 可一并重置位置与尺寸。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.12.0",
        date="2026-12-19",
        title={
            "tr": "F5 Sığınak (Hideout) Kısayolu ve Son Kasaba Algılama",
            "en": "F5 Hideout Hotkey & Last-Town Detection via Client.txt",
            "zh": "F5 藏身处 (Hideout) 快捷键与 Client.txt 城镇识别",
        },
        features={
            "tr": [
                "Ayarlanabilir F5 kısayolu eklendi: Sığınak dışındayken tek tuşla /hideout komutunu gönderir (Türkçe Q dahil tüm klavye düzenlerinde '/' karakteri sorunsuz çalışsın diye panodan yapıştırıp eski panoyu geri yükler).",
                "Pasif logs/Client.txt okuyucu eklendi: Sığınaktayken (Hideout) tekrar F5'e basıldığında (PoE 2'de resmi /town komutu bulunmadığından) Dünya Haritasını (U) açar ve en son ziyaret edilen kasaba adını bildirimle gösterir.",
                "Ayarlar sekmesine 'Sığınak (Hideout) Kısayolu' ve 'Sığınaktayken F5 → Dünya Haritasını (U) aç' seçenekleri eklendi.",
            ],
            "en": [
                "Added configurable F5 hotkey: sends /hideout when outside your Hideout using clipboard paste (works on every keyboard layout including Turkish Q) and restores the previous clipboard.",
                "Added passive logs/Client.txt zone tracker: pressing F5 while already in Hideout opens the World Map (U) — since PoE 2 has no official /town chat command — and displays the last visited town name.",
                "Added 'Hideout Hotkey' and 'Open World Map (U) when in Hideout' settings.",
            ],
            "zh": [
                "新增可自定义 F5 快捷键：不在藏身处时通过剪贴板粘贴发送 /hideout（兼容所有键盘布局），并自动恢复原剪贴板内容。",
                "新增被动 logs/Client.txt 区域追踪：已在藏身处时按 F5 会打开世界地图 (U)（因 PoE 2 无官方 /town 命令），并提示上次访问的城镇名称。",
                "设置页新增藏身处快捷键与“在藏身处按 F5 打开世界地图 (U)”开关。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.11.0",
        date="2026-12-19",
        title={
            "tr": "Tuzak (Trap) Sınıfı, Taban 'Grants Skill' ve Eksik Mod Eşleştirme Düzeltmeleri",
            "en": "Trap Class Support, Base 'Grants Skill' Selection & Inline '+#' Stat Matching Fixes",
            "zh": "支持陷阱 (Trap) 武器类别、底材自带技能勾选与句中 '+#' 词缀匹配修复",
        },
        features={
            "tr": [
                "PoE 2 1.0 ile eklenen Tuzak ('Traps' / 'TrapTool') silah sınıfı resmi 'weapon.trap' Trade2 kategorisiyle tam destekleniyor.",
                "Trade2 istatistik kimliği bulunmayan tüm taban 'Grants Skill: ...' becerileri (ör. 'Grants Skill: Shrapnel Trap') artık seçilebilir 'SKILL / Taban/kategori becerisi' olarak işaretlenir ve seçildiğinde ilgili taban eşya türüne (ör. Clockwork Trap) göre arama yapar.",
            ],
            "en": [
                "Added full support for the PoE 2 1.0 'Traps' ('TrapTool') weapon class mapped to Trade2 category 'weapon.trap'.",
                "Any base-granted 'Grants Skill: ...' line without a Trade2 skill stat ID (such as 'Grants Skill: Shrapnel Trap') is now selectable as an intrinsic skill and filters by the exact item base type (e.g. Clockwork Trap) when enabled.",
            ],
            "zh": [
                "新增对 PoE 2 1.0 陷阱（'Traps' / 'TrapTool'）武器类别的完整支持，对应官方 'weapon.trap' 分类。",
                "所有没有独立 Trade2 ID 的底材自带 'Grants Skill: ...' 技能（如 'Grants Skill: Shrapnel Trap'）现均可勾选，并自动按对应底材（如 Clockwork Trap）检索。",
            ],
        },
        fixes={
            "tr": [
                "Cümle ortasındaki '+# ' işaretli modların eşleşmemesine yol açan hata giderildi (ör. 'Skills which Throw Traps have +1 Cooldown Use' → implicit.stat_4001105802).",
                "'% reduced Attribute Requirements' modu core_stats.json kataloğuna eklendi ('15% reduced Attribute Requirements' → explicit.stat_3639275092).",
            ],
            "en": [
                "Fixed mid-sentence '+#' normalization in StatMatcher (e.g. 'Skills which Throw Traps have +1 Cooldown Use' → implicit.stat_4001105802).",
                "Added 'local_attribute_requirements_+%' to core_stats.json so '% reduced Attribute Requirements' matches explicit.stat_3639275092 with inversion.",
            ],
            "zh": [
                "修复 StatMatcher 中句中 '+#' 归一化问题（例如 'Skills which Throw Traps have +1 Cooldown Use' → implicit.stat_4001105802）。",
                "在 core_stats.json 中补充 'local_attribute_requirements_+%'，使 '% reduced Attribute Requirements' 可正确匹配 explicit.stat_3639275092。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.10.0",
        date="2026-12-19",
        title={
            "tr": "Overlay Filtrelerinde '< | = | >' Karşılaştırma Düğmeleri",
            "en": "'< | = | >' Comparison Toggle Buttons on Overlay Filters",
            "zh": "查价悬浮窗新增 '< | = | >' 比较条件按钮",
        },
        features={
            "tr": [
                "Ctrl+D fiyat penceresindeki her sayısal filtre satırına '<', '=', '>' düğmeleri eklendi: '=' bağımsız aç/kapa çalışır; '<' ve '>' birbirini dışlar ve aktif olana tekrar basıldığında ikisi de pasif olur.",
                "Altı durum doğrudan Trade2 sorgusuna yansır: '<' (10'dan küçük → max 9), '≤' (10 ve küçük → max 10), '=' (tam 10), '≥' (10 ve büyük → min 10), '>' (10'dan büyük → min 11) ve hiçbiri seçili değilken sınır yok (tüm değerler).",
            ],
            "en": [
                "Added '<', '=', '>' toggle buttons on every numeric filter row in the Ctrl+D overlay: '=' toggles independently, while '<' and '>' are mutually exclusive and clicking the active one clears both.",
                "All 6 states map directly to Trade2 queries: '<' (strictly less than), '≤' (less or equal), '=' (exact), '≥' (greater or equal), '>' (strictly greater than), and none (any value).",
            ],
            "zh": [
                "Ctrl+D 查价悬浮窗的每一行数值筛选器新增 '<'、'='、'>' 切换按钮：'=' 可独立开关；'<' 与 '>' 互斥，再次点击当前激活按钮可同时取消。",
                "六种状态直接映射至 Trade2 查询：'<'（严格小于）、'≤'（小于等于）、'='（等于）、'≥'（大于等于）、'>'（严格大于）以及全不选（任意数值）。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.9.2",
        date="2026-12-19",
        title={
            "tr": "Tüm 11 Resmi PoE 2 Oyun İstemcisi Dili Desteği",
            "en": "Full Support for All 11 Official PoE 2 Game Client Languages",
            "zh": "全面支持全部 11 种官方 PoE 2 游戏客户端语言",
        },
        features={
            "tr": [
                "Ctrl+D, Yükseltme Bul ve Craft Rehberi artık PoE 2'nin tüm resmi istemci dillerini otomatik algılayıp destekliyor: English, Türkçe, Français, Deutsch, Português (Brasil), Русский, ไทย, 繁體中文, Español, 한국어 ve 日本語.",
                "Exiled-Exchange-2 (MIT) ve poe2db.tw verilerinden üretilen çevrimdışı dil sözlükleri (her dilde ~3.700 mod şablonu, ~2.500 eşya/taban, ~470–515 eşsiz eşya ve ~45–55 eşya sınıfı) pakete eklendi.",
            ],
            "en": [
                "Ctrl+D, Upgrade Finder, and Craft Advisor now auto-detect and support all 11 official PoE 2 client languages: English, Türkçe, Français, Deutsch, Português (Brasil), Русский, ไทย, 繁體中文, Español, 한국어, and 日本語.",
                "Bundled compact offline dictionaries built from Exiled-Exchange-2 (MIT) and poe2db.tw (~3,700 mod templates, ~2,500 bases, ~470–515 uniques, and ~45–55 item classes per language).",
            ],
            "zh": [
                "Ctrl+D 查价、提升查找与制作建议现已自动识别并支持全部 11 种官方 PoE 2 游戏客户端语言：English、Türkçe、Français、Deutsch、Português (Brasil)、Русский、ไทย、繁體中文、Español、한국어 与 日本語。",
                "内置基于 Exiled-Exchange-2 (MIT) 与 poe2db.tw 构建的紧凑离线词典（每种语言约 3,700 条词缀模板、2,500 种底材与 470–515 件暗金）。",
            ],
        },
        fixes={
            "tr": [
                "Asya ve Tayca istemciler için tam genişlikli iki nokta ('：'), tam genişlikli parantezler ('（）') ve boşluksuz büyülü taban son ek eşleşmesi eklendi.",
                "Korece ('아이템 희귀도:'), Tayca ('ชนิดไอเทม:') ve Geleneksel Çince ('普通' nadirliği) için tespit ve ayrıştırma hataları giderildi; Türkçe taban adlarındaki '/tr/' öneki temizlendi.",
                "Mod şablonu eşleştirmesinde sahte 'pseudo' toplam satırları yerine gerçek 'explicit/implicit' mod şablonlarına öncelik verildi.",
            ],
            "en": [
                "Added full-width colon ('：'), full-width parenthesis ('（）'), and CJK/Thai suffix base matching.",
                "Fixed Korean ('아이템 희귀도:'), Thai ('ชนิดไอเทม:'), and Traditional Chinese ('普通' rarity) detection/parsing; cleaned '/tr/' prefixes from Turkish base entries.",
                "Prioritized real explicit/implicit modifier templates over pseudo-only totals during dictionary generation.",
            ],
            "zh": [
                "新增全角冒号（'：'）、全角括号（'（）'）以及中日泰语底材后缀匹配支持。",
                "修复韩语、泰语与繁体中文稀有度/类别识别，并清理土耳其语底材中的 '/tr/' 前缀。",
                "词典生成时优先保留真实 explicit/implicit 词缀模板，避免被 pseudo 汇总行覆盖。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.9.1",
        date="2026-12-19",
        title={
            "tr": "Türkçe PoE 2 Oyun İstemcisi (Ctrl+D / Ctrl+C) Desteği",
            "en": "Turkish PoE 2 Game Client (Ctrl+D / Ctrl+C) Support",
            "zh": "支持土耳其语 PoE 2 游戏客户端 (Ctrl+D / Ctrl+C)",
        },
        features={
            "tr": [
                "Oyun dili Türkçe iken kopyalanan eşyalar ('Eşya Sınıfı:', 'Nadirlik:', 'Zırh:', 'Gerektirdiği:', 'Eşya Seviyesi:', 'Ön Ek/Son Ek Değiştirici') artık Ctrl+D, Yükseltme Bul ve Craft Rehberi tarafından otomatik tanınıp fiyatlandırılıyor.",
                "poe2db.tw/tr ve poe2db.tw/us üzerinden üretilen çevrimdışı Türkçe↔İngilizce sözlük (2.500+ taban eşya/para/rün, 50+ eşya sınıfı, eşsiz eşyalar ve yüzlerce mod şablonu) pakete eklendi.",
            ],
            "en": [
                "Items copied from the Turkish PoE 2 client ('Eşya Sınıfı:', 'Nadirlik:', 'Zırh:', 'Gerektirdiği:', 'Ön Ek/Son Ek Değiştirici') are now normalized automatically for Ctrl+D, Upgrade Finder, and Craft Advisor.",
                "Bundled an offline Turkish↔English mapping built from poe2db.tw/tr & poe2db.tw/us (2,500+ bases/currencies/runes, 50+ item classes, uniques, and mod templates).",
            ],
            "zh": [
                "现在支持自动识别并转换土耳其语 PoE 2 客户端复制的物品文本（用于 Ctrl+D 查价、提升查找与制作建议）。",
                "内置基于 poe2db.tw/tr 与 poe2db.tw/us 生成的离线土耳其语↔英语映射表（2,500+ 底材/通货/符文、50+ 物品类别、暗金与词缀模板）。",
            ],
        },
        fixes={
            "tr": [
                "app.py içindeki sabit 'Item Class:' kontrolü Türkçe ve İngilizce başlıkları kabul eden is_poe2_item_text() ile değiştirildi.",
                "Büyülü eşya adlarındaki Türkçe ön ek / son ek ayrıştırması ('Mors Kalınlaştırılmış Kolezyum Zırhı' -> 'Colosseum Plate') ve aralık bilgili mod satırları ('%74(68-79) zırh artışı', 'Soğuk Direncine %+26(26-30)') düzeltildi.",
            ],
            "en": [
                "Replaced hardcoded 'Item Class:' clipboard checks in app.py with is_poe2_item_text() accepting both English and Turkish PoE 2 headers.",
                "Added longest-suffix Turkish base extraction for Magic items and roll-range preserving modifier normalization.",
            ],
            "zh": [
                "将 app.py 中硬编码的 'Item Class:' 剪贴板检查替换为同时支持英语与土耳其语的 is_poe2_item_text()。",
                "支持魔法装备土耳其语底材提取与保留数值区间的词缀转换。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.9.0",
        date="2026-12-19",
        title={
            "tr": "Temiz Windows Kurulumu, Otomatik Güncelleyici & Yenilikler Ekranı",
            "en": "Clean Windows Installer, Auto-Updater & What's New Dialog",
            "zh": "纯净 Windows 安装包、自动更新与更新日志弹窗",
        },
        features={
            "tr": [
                "Otomatik ve elle güncelleme kontrolü: Uygulama açılışında veya Ayarlar sekmesinden güncel sürüm kontrol edilir; yeni sürüm varsa sürüm notlarını gösterir, indirir, SHA-256 ile doğrular, kurar ve yeniden başlatır.",
                "Açılışta Yenilikler / Değişiklik Notları ekranı: Yeni sürüme geçildiğinde (veya Ayarlar / tepsi menüsünden istendiğinde) o sürümde neler eklendiği ve düzeltildiği gösterilir.",
                "Çok çözünürlüklü uygulama ikonu (.ico), Windows sürüm kimliği (PE metadata) ve kullanıcı bazlı Inno Setup kurulum sihirbazı (Başlat Menüsü, Masaüstü kısayolu, temiz Kaldırıcı).",
            ],
            "en": [
                "Automatic & manual updates: Checks GitHub Releases on startup or from Settings; shows release notes, downloads, verifies SHA-256 checksums, installs cleanly, and relaunches.",
                "What's New dialog: Displays highlights, fixes, and packaging improvements automatically after each update (and anytime from Settings or the tray menu).",
                "Multi-resolution app icon (.ico), Windows PE version metadata, and per-user Inno Setup installer (Start Menu, optional Desktop shortcut, clean uninstaller).",
            ],
            "zh": [
                "自动与手动更新：启动时或在设置中检查 GitHub Releases；显示更新说明，下载并校验 SHA-256 后自动安装并重启。",
                "更新日志弹窗：每次升级后自动展示新功能与修复内容（也可从设置或托盘菜单随时打开）。",
                "多分辨率应用图标 (.ico)、Windows PE 版本信息以及免管理员权限的 Inno Setup 安装程序（开始菜单、可选桌面快捷方式与干净卸载）。",
            ],
        },
        fixes={
            "tr": [
                "Beklenmedik başlangıç hatalarında uygulamanın sessizce kapanması önlendi; hata günlüğü %LOCALAPPDATA%\\PoE2ExaltOverlay\\logs\\crash.log konumuna yazılıp anlaşılır uyarı gösteriliyor.",
                "Çift tıklama ile aynı anda iki kopya açılıp Ctrl+D / F9 kısayollarının çakışması engellendi.",
                "Kurulum yükseltmesi sırasında çalışan eski sürüm güvenli şekilde kapatılır ve kullanıcı ayarları (%APPDATA%\\PoE2ExaltOverlay) korunur.",
            ],
            "en": [
                "Added friendly crash error dialog and crash log at %LOCALAPPDATA%\\PoE2ExaltOverlay\\logs\\crash.log instead of silent exits.",
                "Added Windows single-instance guard to prevent duplicate launches and Ctrl+D / F9 hotkey conflicts.",
                "Upgrades cleanly close the running instance and preserve all user settings in %APPDATA%\\PoE2ExaltOverlay.",
            ],
            "zh": [
                "新增崩溃错误弹窗与日志记录（%LOCALAPPDATA%\\PoE2ExaltOverlay\\logs\\crash.log），避免启动失败时无提示退出。",
                "新增 Windows 单实例保护，防止重复启动导致 Ctrl+D / F9 快捷键冲突。",
                "升级安装时自动关闭旧进程，并完整保留 %APPDATA%\\PoE2ExaltOverlay 中的个人设置与装备数据。",
            ],
        },
        security={
            "tr": [
                "Antivirüs yanlış uyarılarını azaltmak için kendiliğinden %TEMP% içine açılan --onefile ve UPX sıkıştırma bırakıldı; temiz --onedir + Inno Setup yapısına geçildi.",
                "Her sürümle birlikte SHA256SUMS.txt doğrulama özeti yayınlanır; uygulama içi güncelleyici kurulumu çalıştırmadan önce dosya bütünlüğünü kontrol eder.",
                "Kurulum yönetici (UAC) izni istemeden %LOCALAPPDATA%\\Programs\\PoE2 Exalt Overlay dizinine kurulur.",
            ],
            "en": [
                "Replaced self-extracting --onefile + UPX packaging with clean --onedir + Inno Setup to significantly reduce antivirus heuristic false positives (Norton 360 / Defender).",
                "Every release ships SHA256SUMS.txt; the in-app updater verifies file integrity before running the installer.",
                "Installs per-user into %LOCALAPPDATA%\\Programs\\PoE2 Exalt Overlay without requiring administrator (UAC) privileges.",
            ],
            "zh": [
                "弃用易触发杀毒误报的 --onefile 自解压与 UPX 压缩，改用纯净 --onedir + Inno Setup 安装包（显著降低 Norton 360 / Defender 误报）。",
                "每个版本附带 SHA256SUMS.txt，应用内更新器在执行安装前会校验文件完整性。",
                "默认仅对当前用户安装至 %LOCALAPPDATA%\\Programs\\PoE2 Exalt Overlay，无需管理员权限。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.8.1",
        date="2026-12-17",
        title={
            "tr": "Görünür Altın (+/−) Sayı Kontrol Butonları",
            "en": "Visible Gold (+/−) Stepper Buttons",
            "zh": "高对比度金色 (+/−) 增减按钮",
        },
        fixes={
            "tr": [
                "Windows 11 koyu temada görünmez kalan Maks. Bütçe ve Maks. Lv kutularındaki ok düğmeleri yerine özel çizimli altın − / + butonları eklendi.",
                "Sınırsız metni ve sayılar kesilmeyecek şekilde spinbox genişlikleri artırıldı.",
            ],
            "en": [
                "Replaced nearly invisible Windows 11 dark-mode spinbox arrows with custom-painted gold − / + stepper buttons.",
                "Widened budget and max level inputs so labels like Unlimited never clip.",
            ],
            "zh": [
                "替换 Windows 11 深色模式下几乎不可见的原生箭头，改为定制金色 − / + 按钮。",
                "加宽预算与等级上限输入框，避免「不限」等文本被截断。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.8.0",
        date="2026-12-17",
        title={
            "tr": "PoE 2 Ekipman Paperdoll & Özel Affix/Suffix Arama Stüdyosu",
            "en": "PoE 2 Equipment Paperdoll & Custom Affix/Suffix Search Studio",
            "zh": "PoE 2 角色装备栏与自定义词缀搜索工作室",
        },
        features={
            "tr": [
                "Yükseltme Bul sekmesi 15 yuvalı PoE 2 envanter paperdoll görünümüne taşındı (Silah I/II seti, İkinci El, Zırh, Şişeler, Tılsımlar, Mücevher/Diğer).",
                "Çift modlu arama stüdyosu: Mevcut ekipmanı yükseltmenin yanı sıra boş/dolu herhangi bir yuva için sıfırdan özel Affix/Suffix + Min/Maks + Maks. Lv araması.",
                "Türkçe/İngilizce/Çince mod arama, hızlı stat çipleri (+ Fiziksel DPS, + % Saldırı Hızı vb.) ve giyili eşya üzerine gelince tam PoE 2 önizleme kartı.",
            ],
            "en": [
                "Redesigned Upgrade Finder with a 15-slot PoE 2 equipment paperdoll (Weapon Set I/II, Off-Hand, Flasks, Charms, Jewel/Other).",
                "Dual-mode studio: upgrade equipped items or build custom Affix/Suffix + Min/Max + Max Level queries from scratch.",
                "Bilingual/trilingual mod picker, quick stat chips (+ Phys DPS, + % Attack Speed, etc.), and full PoE 2 hover preview for equipped slots.",
            ],
            "zh": [
                "升级查找页升级为 15 槽位 PoE 2 角色装备视图（武器套装 I/II、副手、药剂、护符、珠宝/其他）。",
                "双模式工作室：支持升级已穿戴装备，也可从零自定义词缀/属性上下限与等级上限进行搜索。",
                "支持三语词缀模糊搜索、快捷属性标签（+ 物理 DPS、+ % 攻速等）以及已装备槽位悬停预览卡片。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.7.2",
        date="2026-12-17",
        title={
            "tr": "Önizleme Kartı, Trade / Hideout Kısayolları & Boyutlandırma",
            "en": "Item Preview Popup, Trade / Hideout Buttons & Resizable Cards",
            "zh": "物品悬停预览、网页/藏身处快捷按钮与可调尺寸卡片",
        },
        features={
            "tr": [
                "Bulunan ilanların üzerine gelince tam PoE 2 eşya önizleme kartı açılır; satırlardan tek tıkla Trade sitesi veya satıcının Hideout'una gidilir.",
                "Overlay kartı ve iç bölmelerin genişlik/yüksekliği sürüklenerek ayarlanabilir ve kaydedilir.",
            ],
            "en": [
                "Hovering any result shows a full PoE 2 item preview card with 1-click Trade site and Travel to Hideout row actions.",
                "Overlay card and internal splitter sizes can be dragged, persisted, and reset.",
            ],
            "zh": [
                "悬停搜索结果即可显示完整 PoE 2 物品预览卡，并支持一键打开 Trade 网页或传送藏身处。",
                "悬浮窗卡片与内部分栏尺寸均可拖拽调整并自动记忆。",
            ],
        },
    ),
    ChangelogEntry(
        version="1.6.0",
        date="2026-12-16",
        title={
            "tr": "Tam Çoklu Dil (TR / EN / ZH) & poe2db.tw Yedek Veri Kaynağı",
            "en": "Full TR / EN / ZH Localization & poe2db.tw Fallback",
            "zh": "完整三语支持 (TR / EN / ZH) 与 poe2db.tw 备用数据源",
        },
        features={
            "tr": [
                "Ayarlardan anında değiştirilebilen Türkçe, İngilizce ve Çince arayüz desteği.",
                "poe.ninja erişilemediğinde otomatik poe2db.tw ekonomi verisi yedeklemesi.",
            ],
            "en": [
                "Instant live language switching between Turkish, English, and Simplified Chinese.",
                "Automatic poe2db.tw economy fallback when poe.ninja is unreachable.",
            ],
            "zh": [
                "设置中即时切换土耳其语、英语与简体中文界面。",
                "当 poe.ninja 不可用时自动回退至 poe2db.tw 经济数据。",
            ],
        },
    ),
)


def get_changelog_entries() -> tuple[ChangelogEntry, ...]:
    return CHANGELOG_ENTRIES


def get_entry_for_version(version: str) -> ChangelogEntry | None:
    clean = version.strip().lstrip("vV")
    for entry in CHANGELOG_ENTRIES:
        if entry.version == clean:
            return entry
    return None


def _pick_lang_text(mapping: dict[str, str], lang: str) -> str:
    return mapping.get(lang) or mapping.get("en") or mapping.get("tr") or ""


def _pick_lang_list(mapping: dict[str, list[str]], lang: str) -> list[str]:
    return list(mapping.get(lang) or mapping.get("en") or mapping.get("tr") or [])


def _section_headers(lang: str) -> tuple[str, str, str]:
    if lang == "en":
        return ("✨ New Features", "🛠️ Fixes & Improvements", "🛡️ Installer & Security")
    if lang == "zh":
        return ("✨ 新增功能", "🛠️ 修复与改进", "🛡️ 安装与安全")
    return ("✨ Yenilikler", "🛠️ Düzeltmeler & İyileştirmeler", "🛡️ Kurulum & Güvenlik")


def render_entry_html(entry: ChangelogEntry, lang: str | None = None, is_current: bool = True) -> str:
    active_lang = (lang or get_language() or "tr").lower()
    if active_lang.startswith("zh"):
        active_lang = "zh"
    elif active_lang not in ("tr", "en"):
        active_lang = "tr"

    h_feat, h_fix, h_sec = _section_headers(active_lang)
    title = html.escape(_pick_lang_text(entry.title, active_lang))
    title_col = "#F6DC93" if is_current else "#CFD6E6"
    ver_bg = "#2B2314" if is_current else "#1A2030"
    ver_border = "#C89B3C" if is_current else "#313B52"

    parts = [
        f"<div style='margin-bottom:12px;padding:10px 12px;background:#131823;border:1px solid {ver_border};border-radius:6px;'>",
        f"<div style='margin-bottom:6px;'>"
        f"<span style='background:{ver_bg};color:{title_col};font-weight:700;padding:2px 7px;border-radius:4px;'>v{html.escape(entry.version)}</span> "
        f"<span style='color:{title_col};font-weight:700;font-size:13px;'>{title}</span> "
        f"<span style='color:#7E879E;font-size:11px;'>· {html.escape(entry.date)}</span>"
        f"</div>",
    ]

    for heading, items, col in (
        (h_feat, _pick_lang_list(entry.features, active_lang), "#6EE7A8"),
        (h_fix, _pick_lang_list(entry.fixes, active_lang), "#8AB8FF"),
        (h_sec, _pick_lang_list(entry.security, active_lang), "#F3CA63"),
    ):
        if not items:
            continue
        parts.append(f"<div style='color:{col};font-weight:700;font-size:11px;margin:6px 0 3px 0;'>{html.escape(heading)}</div>")
        parts.append("<ul style='margin:0 0 4px 16px;padding:0;color:#D8DFEC;font-size:11px;'>")
        for bullet in items:
            parts.append(f"<li style='margin-bottom:3px;'>{html.escape(bullet)}</li>")
        parts.append("</ul>")

    parts.append("</div>")
    return "".join(parts)


def render_all_changelog_html(lang: str | None = None, highlight_version: str | None = None) -> str:
    blocks = []
    hl = (highlight_version or "").strip().lstrip("vV")
    for idx, entry in enumerate(CHANGELOG_ENTRIES):
        is_cur = (entry.version == hl) if hl else (idx == 0)
        blocks.append(render_entry_html(entry, lang=lang, is_current=is_cur))
    return (
        "<div style='font-family:\"Segoe UI\",\"Microsoft YaHei UI\",\"Noto Sans\",sans-serif;color:#D8DFEC;'>"
        + "".join(blocks)
        + "</div>"
    )


def render_markdown_release_notes(version: str) -> str:
    """GitHub Release açıklaması için Türkçe + İngilizce Markdown notları üretir."""
    clean = version.strip().lstrip("vV")
    entry = get_entry_for_version(clean)
    if entry is None:
        return f"# PoE2 Exalt Overlay v{clean}\n"

    lines: list[str] = [
        f"## PoE2 Exalt Overlay v{entry.version} ({entry.date})",
        "",
        f"### 🇹🇷 {_pick_lang_text(entry.title, 'tr')}",
    ]
    for sec_title, items in (
        ("Yenilikler", entry.features.get("tr", [])),
        ("Düzeltmeler & İyileştirmeler", entry.fixes.get("tr", [])),
        ("Kurulum & Güvenlik", entry.security.get("tr", [])),
    ):
        if items:
            lines.append(f"#### {sec_title}")
            for b in items:
                lines.append(f"- {b}")
            lines.append("")

    lines.append(f"### 🇬🇧 {_pick_lang_text(entry.title, 'en')}")
    for sec_title, items in (
        ("New Features", entry.features.get("en", [])),
        ("Fixes & Improvements", entry.fixes.get("en", [])),
        ("Installer & Security", entry.security.get("en", [])),
    ):
        if items:
            lines.append(f"#### {sec_title}")
            for b in items:
                lines.append(f"- {b}")
            lines.append("")

    lines.extend([
        "---",
        "**İndirme / Downloads:**",
        "- **`PoE2-Exalt-Overlay-Setup.exe`** — Önerilen Windows kurulum dosyası (yönetici izni istemez, otomatik güncellemeyi destekler, temiz kaldırıcı içerir).",
        "- **`PoE2-Exalt-Overlay-Portable-Windows.zip`** — Kurulumsuz taşınabilir klasör sürümü (`--onedir`).",
        "- **`SHA256SUMS.txt`** — Dosya bütünlüğü doğrulama özetleri.",
    ])
    return "\n".join(lines).strip() + "\n"


def markdown_to_simple_html(md_text: str) -> str:
    """GitHub Release Markdown metnini güvenli, koyu tema HTML'e dönüştürür."""
    if not md_text.strip():
        return ""
    out: list[str] = [
        "<div style='font-family:\"Segoe UI\",\"Microsoft YaHei UI\",\"Noto Sans\",sans-serif;"
        "color:#D8DFEC;font-size:11px;line-height:1.45;'>"
    ]
    in_list = False

    def _inline_fmt(raw: str) -> str:
        esc = html.escape(raw)
        esc = re.sub(r"\*\*(.+?)\*\*", r"<b style='color:#F6DC93;'>\1</b>", esc)
        esc = re.sub(
            r"`([^`]+)`",
            r"<span style='background:#1D2434;color:#A9D6FF;padding:1px 4px;border-radius:3px;'>\1</span>",
            esc,
        )
        return esc

    for line in md_text.splitlines():
        s = line.strip()
        if not s:
            if in_list:
                out.append("</ul>")
                in_list = False
            continue
        if s == "---":
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append("<hr style='border:none;border-top:1px solid #2A3244;margin:8px 0;'/>")
        elif s.startswith("#### "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<div style='color:#6EE7A8;font-weight:700;margin:6px 0 3px 0;'>{_inline_fmt(s[5:])}</div>")
        elif s.startswith("### "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<div style='color:#F3CA63;font-weight:700;font-size:12px;margin:8px 0 4px 0;'>{_inline_fmt(s[4:])}</div>")
        elif s.startswith("## "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<div style='color:#FFE69A;font-weight:700;font-size:13px;margin:4px 0 6px 0;'>{_inline_fmt(s[3:])}</div>")
        elif s.startswith("# "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<div style='color:#FFE69A;font-weight:700;font-size:14px;margin:4px 0 6px 0;'>{_inline_fmt(s[2:])}</div>")
        elif s.startswith("- ") or s.startswith("* "):
            if not in_list:
                out.append("<ul style='margin:2px 0 6px 16px;padding:0;'>")
                in_list = True
            out.append(f"<li style='margin-bottom:3px;'>{_inline_fmt(s[2:])}</li>")
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<p style='margin:3px 0;'>{_inline_fmt(s)}</p>")

    if in_list:
        out.append("</ul>")
    out.append("</div>")
    return "".join(out)
