"""Fetch a complete, versioned snapshot. Publish its directory only after success."""

from __future__ import annotations
import concurrent.futures as futures
import json
import re
import shutil
import tempfile
import time
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

FEED = "https://www.dota2.com/datafeed/"
CDN = "https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/"
ODOTA = "https://raw.githubusercontent.com/odota/dotaconstants/master/build/"
SLOTS = ("Q", "W", "E", "D", "F", "R")

# Confirmed by Valve's English hero descriptions for 7.42a. Descriptions of a
# passive upgrade alone are not evidence that the player can press a key.
ACTIVE_UPGRADES = {
    "brewmaster_liquid_courage": ("shard", "can be activated"),
    "bristleback_bristleback": ("scepter", "adds active ability"),
    "huskar_berserkers_blood": ("shard", "can activate"),
    "lone_druid_spirit_link": ("scepter", "connects to the target allied hero"),
    "meepo_divided_we_stand": ("shard", "can be cast"),
    "night_stalker_hunter_in_the_night": ("shard", "may be cast"),
    "phantom_lancer_juxtapose": ("shard", "adds an active ability"),
    "spectre_dispersion": ("shard", "can be activated"),
    "storm_spirit_overload": ("shard", "can be activated"),
    "techies_mutually_assured_destruction": ("shard", "becomes an active ability"),
    "shredder_reactive_armor": ("scepter", "can now be activated"),
    "visage_gravekeepers_cloak": ("shard", "gains an active component"),
}

# The base ability's notes explicitly identify the replacement in this slot.
REPLACEMENTS = {
    "alchemist_unstable_concoction_throw": ("alchemist_unstable_concoction", "replaced by unstable concoction throw"),
    "ancient_apparition_ice_blast_release": ("ancient_apparition_ice_blast", "replaced by release"),
    "bane_nightmare_end": ("bane_nightmare", "replaced with nightmare end"),
}


def review_actions(actions, patch, details=None):
    by_id = {a["id"]: a for a in actions}
    for name, (upgrade, evidence) in ACTIVE_UPGRADES.items():
        action = by_id.get(name)
        if not action or not action["passive"]:
            continue
        verified = (evidence in details.get(name, {}).get(upgrade + "_loc", "").lower()
                    if details is not None else patch == "7.42a")
        if verified:
            action["active_upgrade"] = upgrade
            if upgrade not in action["upgrades"]:
                action["upgrades"].append(upgrade)
    for name, (parent, evidence) in REPLACEMENTS.items():
        if name not in by_id or parent not in by_id or by_id[name]["key"]:
            continue
        verified = (any(evidence in note.lower() for note in details.get(parent, {}).get("notes_loc", []))
                    if details is not None else patch == "7.42a")
        if verified:
            by_id[name]["key"] = by_id[parent]["key"]


def get(url):
    for attempt in range(4):
        try:
            with urlopen(Request(url, headers={"User-Agent": "DotaVoiceControl/1.0"}), timeout=25) as res:
                return res.read()
        except HTTPError as exc:
            if exc.code in (403, 404) or attempt == 3:
                raise
        except OSError:
            if attempt == 3:
                raise
        time.sleep(1 + attempt)


def identifier(value):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", value):
        raise ValueError("Некорректный идентификатор из каталога")
    return value


def build(destination: Path, progress=lambda msg: None):
    destination.mkdir(parents=True, exist_ok=True)
    rows = json.loads(get(FEED + "herolist?language=english"))["result"]["data"]["heroes"]
    slots = json.loads(get(ODOTA + "hero_abilities.json"))
    extra = json.loads(get(ODOTA + "abilities.json"))
    patch = json.loads(get(FEED + "patchnoteslist?language=english"))["patches"][-1]["patch_number"]
    rows = [r for r in rows if r["name"] != "npc_dota_hero_invoker"]
    if not rows or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Пустой или повреждённый каталог")
    for d in ("portraits", "abilities", "banners"):
        (destination / d).mkdir(exist_ok=True)

    def art(kind, name, remote, required=True):
        path = destination / kind / (identifier(name) + Path(remote).suffix)
        if not path.exists():
            try:
                data = get(CDN + remote)
            except HTTPError as exc:
                if exc.code == 404 and not required:
                    return ""
                raise
            if not data.startswith((b"\x89PNG", b"\xff\xd8")):
                raise ValueError("Некорректное изображение " + name)
            path.write_bytes(data)
        return path.relative_to(destination).as_posix()

    innate_art = art("abilities", "innate_icon", "icons/innate_icon.png")
    variant_icons = {
        "monkey_king_primal_spring_early": "monkey_king_primal_spring",
        "tusk_launch_snowball": "tusk_snowball",
        "batrider_sticky_napalm_application_damage": "batrider_sticky_napalm",
    }

    def fetch_hero(row):
        key = identifier(row["name"].removeprefix("npc_dota_hero_"))
        record = json.loads(get(FEED + "herodata?language=english&hero_id=" + str(int(row["id"]))))[
            "result"
        ]["data"]["heroes"][0]
        if record["id"] != row["id"]:
            raise ValueError("Ошибка идентификатора героя")
        portrait = art("portraits", key, f"heroes/{key}.png")
        banner = art("banners", key, f"heroes/social/{key}.jpg", False)
        order = slots.get(row["name"], {}).get("abilities", [])
        detailed = {a["name"]: a for a in record["abilities"]}
        for facet in record.get("facet_abilities", []):
            if isinstance(facet, dict):
                for a in facet.get("abilities", []):
                    if isinstance(a, dict) and a.get("name"):
                        detailed.setdefault(a["name"], a)
        actions = []
        for name in dict.fromkeys([*order, *detailed]):
            if name.startswith(("generic_hidden", "special_bonus", "attribute_bonus")):
                continue
            info = detailed.get(name, {})
            other = extra.get(name, {})
            title = info.get("name_loc") or other.get("dname")
            if not title or title.endswith(":"):
                continue
            pos = order.index(name) if name in order else -1
            passive = bool(int(info.get("behavior", 0)) & 2) or "Passive" in (other.get("behavior") or [])
            innate = bool(info.get("ability_is_innate"))
            granted = (
                "scepter"
                if info.get("ability_is_granted_by_scepter")
                else "shard"
                if info.get("ability_is_granted_by_shard")
                else ""
            )
            ultimate = info.get("type") == 1
            group = granted or (
                "main" if (0 <= pos <= 2 or ultimate) and not (innate and passive) else "extra"
            )
            binding = (
                SLOTS[pos]
                if 0 <= pos < len(SLOTS) and not (innate and passive)
                else ("R" if ultimate else "")
            )
            upgrades = [
                tag for tag in ("scepter", "shard") if info.get("ability_has_" + tag) or tag == granted
            ]
            icon = art("abilities", name, f"abilities/{name}.png", False)
            if not icon:
                parent = variant_icons.get(name)
                icon = art("abilities", parent, f"abilities/{parent}.png", False) if parent else innate_art
            actions.append(
                dict(
                    id=name,
                    name=title,
                    key=binding,
                    group=group,
                    upgrades=upgrades,
                    icon=icon,
                    passive=passive,
                    innate=innate,
                )
            )
        review_actions(actions, patch, detailed)
        if not actions:
            raise ValueError("Нет способностей " + key)
        return dict(
            id=key,
            name=row["name_loc"],
            attr=row["primary_attr"],
            melee=record["attack_capability"] == 1,
            portrait=portrait,
            banner=banner,
            actions=actions,
        )

    heroes = []
    with futures.ThreadPoolExecutor(max_workers=8) as pool:
        for completed in futures.as_completed([pool.submit(fetch_hero, row) for row in rows]):
            hero = completed.result()
            heroes.append(hero)
            progress(f"{len(heroes)}/{len(rows)} · {hero['name']}")
    heroes.sort(key=lambda h: h["name"].casefold())
    result = dict(schema=1, reviewed_mechanics=True, patch=patch, date=date.today().isoformat(), heroes=heroes)
    (destination / "catalog.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf8"
    )
    return result


def update_library(store: Path, progress):
    store.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="catalog-", dir=store))
    try:
        build(stage, progress)
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return stage


def activate_library(store: Path, stage: Path):
    pointer = store / "current.tmp"
    pointer.write_text(stage.name, encoding="utf8")
    pointer.replace(store / "current")
