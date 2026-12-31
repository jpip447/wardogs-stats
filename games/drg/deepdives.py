"""Fetch and validate the weekly Deep Dive rotation.

Primary source: https://drgapi.com/v1/deepdives
Fallback: MoritzHayden/drg-api JSON on GitHub
Optional cross-check: hoxxes-briefing
Freshness: Ghost Ship seeds at https://drg.ghostship.dk/events/deepdive
and rejection of a rotation that matches last week's stored seeds.
"""
from __future__ import annotations

import logging
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any

from fetch import Client, FetchError

log = logging.getLogger("drg.deepdives")

DRGAPI_URL = "https://drgapi.com/v1/deepdives"
FALLBACK_URL = "https://raw.githubusercontent.com/MoritzHayden/drg-api/main/src/v1/json/deep_dives.json"
HOXXES_URL = "https://hoxxes-briefing.vercel.app/api/v1/briefing"
GHOSTSHIP_URL = "https://drg.ghostship.dk/events/deepdive"

BIOME_LABELS = {
    "fungusbogs": "Fungus Bogs",
    "hollowbough": "Hollow Bough",
    "crystallinecaverns": "Crystalline Caverns",
    "radioactiveexclusionzone": "Radioactive Exclusion Zone",
    "densebiozone": "Dense Biozone",
    "saltpits": "Salt Pits",
    "sandblastedcorridors": "Sandblasted Corridors",
    "magma core": "Magma Core",
    "magmacore": "Magma Core",
    "glacialstrata": "Glacial Strata",
    "azureweald": "Azure Weald",
}

OBJECTIVE_KIND = {
    "MiningExpedition": "Morkite",
    "EggHunt": "Egg",
    "SalvageOperation": "Mule",
    "PointExtraction": "Aquarq",
    "EscortDuty": "Escort Duty",
    "OnSiteRefining": "On-site Refining",
    "Elimination": "Elimination",
    "Sabotage": "Industrial Sabotage",
    "DeepScan": "Crystal Scan",
    "HeavyExtraction": "Resinite Mass",
    "Blackbox": "Black Box",
}


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def current_reset(now: datetime | None = None) -> datetime:
    """Most recent Thursday 11:00 UTC at or before now."""
    now = now or datetime.now(timezone.utc)
    now = now.astimezone(timezone.utc)
    # Monday=0 ... Thursday=3
    days_since_thu = (now.weekday() - 3) % 7
    reset = (now - timedelta(days=days_since_thu)).replace(hour=11, minute=0, second=0, microsecond=0)
    if now < reset:
        reset -= timedelta(days=7)
    return reset


def wait_deadline(now: datetime | None = None) -> datetime:
    """Friday 12:00 UTC after the current Thursday reset."""
    reset = current_reset(now)
    return reset + timedelta(days=1, hours=1)


def pretty_biome(value: str | None) -> str | None:
    if not value:
        return None
    key = "".join(ch for ch in value.lower() if ch.isalnum())
    return BIOME_LABELS.get(key, value)


def pretty_token(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() == "null":
        return None
    if " " in text or any(ch.isdigit() for ch in text):
        return text
    # CamelCase -> words
    out = []
    for i, ch in enumerate(text):
        if i and ch.isupper() and (text[i - 1].islower() or (i + 1 < len(text) and text[i + 1].islower())):
            out.append(" ")
        out.append(ch)
    return "".join(out)


def _objective_from_hoxxes(obj: dict | None) -> str | None:
    if not obj:
        return None
    kind = obj.get("kind") or ""
    label = OBJECTIVE_KIND.get(kind, pretty_token(kind) or kind)
    if kind == "MiningExpedition" and obj.get("morkite"):
        return f"Morkite x{obj['morkite']}"
    if kind == "EggHunt" and obj.get("eggs"):
        return f"Egg x{obj['eggs']}"
    if kind == "SalvageOperation" and obj.get("miniMules"):
        return f"Mule x{obj['miniMules']}"
    if kind == "DeepScan" and obj.get("resonanceCrystals"):
        return f"Crystal Scan x{obj['resonanceCrystals']}"
    if kind == "HeavyExtraction" and obj.get("resiniteMasses"):
        n = obj["resiniteMasses"]
        return f"Resinite Mass x{n}"
    if kind == "Blackbox":
        return "Black Box"
    if kind == "EscortDuty":
        return "Escort Duty"
    if kind == "PointExtraction" and obj.get("aquarqs"):
        return f"Aquarq x{obj['aquarqs']}"
    return label


def normalize_drgapi(payload: dict, source: str) -> dict:
    variants = []
    for raw in payload.get("variants") or []:
        stages = []
        for st in raw.get("stages") or []:
            stages.append({
                "id": int(st.get("id") or len(stages) + 1),
                "primary": pretty_token(st.get("primary")),
                "secondary": pretty_token(st.get("secondary")),
                "anomaly": pretty_token(st.get("anomaly")),
                "warning": pretty_token(st.get("warning")),
            })
        variants.append({
            "type": raw.get("type") or "",
            "name": pretty_token(raw.get("name")),
            "biome": pretty_biome(raw.get("biome")),
            "seed": raw.get("seed"),
            "stages": stages,
        })
    return {
        "startTime": payload.get("startTime"),
        "endTime": payload.get("endTime"),
        "variants": variants,
        "source": source,
    }


def normalize_hoxxes(payload: dict) -> dict:
    dives = payload.get("dives") or {}
    mapping = [("normal", "Deep Dive"), ("elite", "Elite Deep Dive")]
    variants = []
    for key, dive_type in mapping:
        raw = dives.get(key) or {}
        stages = []
        for i, mission in enumerate(raw.get("missions") or [], 1):
            stages.append({
                "id": i,
                "primary": _objective_from_hoxxes(mission.get("primaryObjective")),
                "secondary": _objective_from_hoxxes(mission.get("secondaryObjective")),
                "anomaly": pretty_token(mission.get("anomaly")),
                "warning": pretty_token(mission.get("warning")),
            })
        variants.append({
            "type": dive_type,
            "name": pretty_token(raw.get("name")),
            "biome": pretty_biome(raw.get("biome")),
            "seed": payload.get("seed") if key == "elite" else None,
            "stages": stages,
        })
    return {
        "startTime": payload.get("release"),
        "endTime": payload.get("expiration"),
        "variants": variants,
        "source": "hoxxes-briefing",
        "hoxxes_seed": payload.get("seed"),
        "hoxxes_confidence": payload.get("confidence"),
    }


def _variant(data: dict, dive_type: str) -> dict | None:
    want = dive_type.lower()
    for v in data.get("variants") or []:
        if (v.get("type") or "").lower() == want:
            return v
    return None


def fill_nulls(primary: dict, extras: list[dict]) -> dict:
    """Copy missing names/objectives from later sources when seeds or types match."""
    out = deepcopy(primary)
    for extra in extras:
        for dive_type in ("Deep Dive", "Elite Deep Dive"):
            dst = _variant(out, dive_type)
            src = _variant(extra, dive_type)
            if not dst or not src:
                continue
            if dst.get("seed") and src.get("seed") and int(dst["seed"]) != int(src["seed"]):
                continue
            for field in ("name", "biome", "seed"):
                if not dst.get(field) and src.get(field):
                    dst[field] = src[field]
            src_stages = {int(s["id"]): s for s in src.get("stages") or []}
            for stage in dst.get("stages") or []:
                other = src_stages.get(int(stage["id"]))
                if not other:
                    continue
                for field in ("primary", "secondary", "anomaly", "warning"):
                    if not stage.get(field) and other.get(field):
                        stage[field] = other[field]
        if not out.get("startTime") and extra.get("startTime"):
            out["startTime"] = extra["startTime"]
        if not out.get("endTime") and extra.get("endTime"):
            out["endTime"] = extra["endTime"]
    return out


def seeds_of(data: dict) -> tuple[int | None, int | None]:
    normal = _variant(data, "Deep Dive") or {}
    elite = _variant(data, "Elite Deep Dive") or {}
    n = normal.get("seed")
    e = elite.get("seed")
    return (int(n) if n is not None else None, int(e) if e is not None else None)


def missing_fields(data: dict) -> list[str]:
    missing = []
    for dive_type in ("Deep Dive", "Elite Deep Dive"):
        v = _variant(data, dive_type)
        if not v:
            missing.append(f"{dive_type} missing")
            continue
        if not v.get("name"):
            missing.append(f"{dive_type} name")
        if not v.get("biome"):
            missing.append(f"{dive_type} biome")
        if v.get("seed") is None:
            missing.append(f"{dive_type} seed")
        stages = v.get("stages") or []
        if len(stages) < 2:
            missing.append(f"{dive_type} stages")
        for st in stages:
            if not st.get("primary"):
                missing.append(f"{dive_type} stage {st.get('id')} primary")
    return missing


def validate(
    data: dict,
    ghost: dict | None,
    previous_seeds: tuple[int | None, int | None] | None,
    now: datetime | None = None,
) -> tuple[bool, list[str]]:
    now = now or datetime.now(timezone.utc)
    reasons: list[str] = []
    reset = current_reset(now)
    start = parse_ts(data.get("startTime"))
    end = parse_ts(data.get("endTime"))
    if start is None:
        reasons.append("missing startTime")
    elif start < reset - timedelta(hours=1):
        reasons.append(f"startTime {data.get('startTime')} is before this week's reset {iso_z(reset)}")
    if end is not None and end <= now:
        reasons.append(f"endTime {data.get('endTime')} already passed")

    normal_seed, elite_seed = seeds_of(data)
    if ghost:
        g_seed = ghost.get("Seed")
        g_v2 = ghost.get("SeedV2")
        g_exp = parse_ts(ghost.get("ExpirationTime"))
        if g_exp and g_exp <= now:
            reasons.append("Ghost Ship ExpirationTime already passed")
        if g_seed is not None and normal_seed is not None and int(g_seed) != int(normal_seed):
            reasons.append(f"Deep Dive seed {normal_seed} != Ghost Ship Seed {g_seed}")
        if g_v2 is not None and elite_seed is not None and int(g_v2) != int(elite_seed):
            reasons.append(f"Elite seed {elite_seed} != Ghost Ship SeedV2 {g_v2}")
        if g_seed is not None and normal_seed is None:
            reasons.append("Deep Dive seed missing")
        if g_v2 is not None and elite_seed is None:
            reasons.append("Elite seed missing")
    else:
        reasons.append("Ghost Ship seed endpoint unavailable")

    if previous_seeds:
        prev_n, prev_e = previous_seeds
        if prev_n is not None and normal_seed is not None and int(prev_n) == int(normal_seed):
            reasons.append("Deep Dive seed matches last week's stored rotation")
        if prev_e is not None and elite_seed is not None and int(prev_e) == int(elite_seed):
            reasons.append("Elite seed matches last week's stored rotation")

    missing = missing_fields(data)
    # Names can lag; treat missing names as a warning unless everything else is fresh.
    hard_missing = [m for m in missing if not m.endswith(" name")]
    if hard_missing:
        reasons.extend(hard_missing)
    return (len(reasons) == 0, reasons + [f"note: {m}" for m in missing if m.endswith(" name")])


def fetch_ghostship(client: Client) -> dict | None:
    try:
        data = client.get_json(GHOSTSHIP_URL)
    except FetchError as e:
        log.warning("Ghost Ship deep dive endpoint failed: %s", e)
        return None
    if not isinstance(data, dict) or "Seed" not in data:
        log.warning("unexpected Ghost Ship payload: %s", str(data)[:200])
        return None
    log.info("ghost ship: Seed=%s SeedV2=%s ExpirationTime=%s",
             data.get("Seed"), data.get("SeedV2"), data.get("ExpirationTime"))
    return data


def fetch_rotation(client: Client) -> tuple[dict, dict | None, list[str]]:
    notes: list[str] = []
    primary = None
    extras: list[dict] = []

    try:
        raw = client.get_json(DRGAPI_URL)
        if isinstance(raw, dict) and raw.get("variants"):
            primary = normalize_drgapi(raw, "drgapi.com")
            log.info("drgapi: start=%s dives=%s", raw.get("startTime"),
                     [(v.get("type"), v.get("name"), v.get("seed")) for v in primary["variants"]])
        else:
            notes.append("drgapi returned an unexpected shape")
    except FetchError as e:
        notes.append(f"drgapi failed: {e}")
        log.warning("drgapi failed: %s", e)

    try:
        raw = client.get_json(FALLBACK_URL)
        if isinstance(raw, dict) and raw.get("variants"):
            extras.append(normalize_drgapi(raw, "drg-api github fallback"))
            log.info("fallback json: start=%s", raw.get("startTime"))
    except FetchError as e:
        notes.append(f"fallback failed: {e}")
        log.warning("fallback deep dive JSON failed: %s", e)

    try:
        raw = client.get_json(HOXXES_URL)
        if isinstance(raw, dict) and raw.get("dives"):
            extras.append(normalize_hoxxes(raw))
            log.info("hoxxes briefing: release=%s confidence=%s", raw.get("release"), raw.get("confidence"))
    except FetchError as e:
        notes.append(f"hoxxes cross-check failed: {e}")
        log.warning("hoxxes briefing failed: %s", e)

    if primary is None:
        if extras:
            primary = extras[0]
            extras = extras[1:]
            notes.append(f"used fallback source {primary.get('source')}")
        else:
            raise FetchError("no Deep Dive source returned usable data")

    filled = fill_nulls(primary, extras)
    ghost = fetch_ghostship(client)
    return filled, ghost, notes
