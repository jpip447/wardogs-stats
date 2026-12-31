"""Build the weekly Deep Dive briefing story from data/drg.db."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
CREDIT = "Deep Dive data: drgapi.com"
DISCLAIMER = "Unofficial fan content, not affiliated with Ghost Ship Games."
HASHTAGS = ["#DeepRockGalactic", "#DRG", "#DeepDive", "#Hoxxes", "#Gaming"]


@dataclass
class Stage:
    stage_id: int
    primary: str
    secondary: str | None
    anomaly: str | None
    warning: str | None


@dataclass
class Dive:
    dive_type: str
    name: str
    biome: str
    seed: int | None
    stages: list[Stage]


@dataclass
class Suggestion:
    klass: str
    tip: str
    because: str


@dataclass
class Beat:
    kind: str
    kicker: str
    title: str
    voice: str
    duration: float
    payload: dict = field(default_factory=dict)


@dataclass
class Story:
    start_time: str
    end_time: str
    date_label: str
    normal: Dive
    elite: Dive
    suggestions: list[Suggestion]
    hook: str
    hook_sub: str
    hook_voice: str
    hook_duration: float
    beats: list[Beat]
    end_voice: str
    end_duration: float
    caption: str
    script: str = ""


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def load_table(path: Path | None = None) -> dict:
    path = path or (ROOT / "suggestions.yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _match_key(table: dict, value: str | None) -> dict | None:
    if not value:
        return None
    if value in table:
        return table[value]
    lower = {k.lower(): v for k, v in table.items()}
    if value.lower() in lower:
        return lower[value.lower()]
    for key, item in table.items():
        if key.lower() in value.lower() or value.lower() in key.lower():
            return item
    return None


def pick_suggestions(dives: list[Dive], table: dict, n: int = 3) -> list[Suggestion]:
    picked: list[Suggestion] = []
    used_class: set[str] = set()

    def add(item: dict | None, because: str) -> None:
        if not item or len(picked) >= n:
            return
        klass = item.get("class") or "Team"
        tip = (item.get("tip") or "").strip()
        if not tip:
            return
        if klass in used_class and len(picked) < n:
            # Prefer unused classes, but allow a repeat if we run out.
            if any(s.klass == klass for s in picked):
                return
        picked.append(Suggestion(klass=klass, tip=tip, because=because))
        used_class.add(klass)

    warnings = table.get("warnings") or {}
    anomalies = table.get("anomalies") or {}
    objectives = table.get("objectives") or {}

    for dive in dives:
        for stage in dive.stages:
            add(_match_key(warnings, stage.warning), stage.warning or "")
    for dive in dives:
        for stage in dive.stages:
            add(_match_key(anomalies, stage.anomaly), stage.anomaly or "")
    for dive in dives:
        for stage in dive.stages:
            add(_match_key(objectives, stage.primary), stage.primary or "")
            add(_match_key(objectives, stage.secondary), stage.secondary or "")
    for item in table.get("defaults") or []:
        add(item, "general")
    return picked[:n]


def _load_dive(conn: sqlite3.Connection, dive_id: int, dive_type: str) -> Dive:
    row = conn.execute(
        "SELECT * FROM deep_dive_variants WHERE dive_id = ? AND dive_type = ?",
        (dive_id, dive_type),
    ).fetchone()
    if not row:
        raise RuntimeError(f"missing {dive_type} in dive_id={dive_id}")
    stages = []
    for st in conn.execute(
        """SELECT * FROM deep_dive_stages
           WHERE dive_id = ? AND dive_type = ? ORDER BY stage_id""",
        (dive_id, dive_type),
    ):
        stages.append(Stage(
            stage_id=st["stage_id"],
            primary=st["primary_obj"] or "Unknown objective",
            secondary=st["secondary_obj"],
            anomaly=st["anomaly"],
            warning=st["warning"],
        ))
    return Dive(
        dive_type=dive_type,
        name=row["name"] or "Name pending",
        biome=row["biome"] or "Unknown biome",
        seed=row["seed"],
        stages=stages,
    )


def _stage_bits(stage: Stage) -> str:
    bits = [stage.primary]
    if stage.secondary:
        bits.append(stage.secondary)
    if stage.warning:
        bits.append(stage.warning)
    if stage.anomaly:
        bits.append(stage.anomaly)
    return ", ".join(bits)


def _speak_objective(text: str) -> str:
    raw = (text or "").strip()
    lower = raw.lower()
    if lower.startswith("mule"):
        return "a salvage run"
    if lower.startswith("escort"):
        return "an escort"
    if lower.startswith("black box"):
        return "a black box recovery"
    if lower.startswith("on-site") or lower.startswith("refin"):
        return "on-site refining"
    if lower.startswith("industrial") or lower.startswith("sabotage"):
        return "industrial sabotage"
    if lower.startswith("morkite"):
        return "a morkite mining run"
    if lower.startswith("egg"):
        return "an egg hunt"
    if lower.startswith("crystal"):
        return "a crystal scan"
    if lower.startswith("aquarq"):
        return "a point extraction"
    if lower.startswith("resinite"):
        return "a resinite hunt"
    return raw


def _stage_phrase(stage: Stage) -> str:
    piece = _speak_objective(stage.primary)
    if stage.warning:
        piece += f" with {stage.warning}"
    return piece


def _short_stages(dive: Dive, lead: bool = True) -> str:
    stages = [_speak_objective(stage.primary) for stage in dive.stages]
    if len(stages) >= 3:
        body = f"{stages[0].capitalize()}, then {stages[1]}, then {stages[2]}."
    elif stages:
        body = "Then ".join(stages) + "."
    else:
        body = "The stage list is still pending."
    if lead:
        return body
    warnings = [stage.warning for stage in dive.stages if stage.warning]
    if warnings:
        body += f" Watch for {warnings[0]} along the way."
    return body


def _voice_dive(dive: Dive) -> str:
    import sys
    from pathlib import Path as _Path

    video = _Path(__file__).resolve().parents[2] / "video"
    if str(video) not in sys.path:
        sys.path.insert(0, str(video))
    from hostscript import drg_stages

    label = "Elite Deep Dive" if "Elite" in dive.dive_type else "Deep Dive"
    return drg_stages(
        dive.name,
        label,
        dive.name,
        dive.biome,
        [_stage_phrase(stage) for stage in dive.stages],
    )


def _caption(story_date: str, normal: Dive, elite: Dive, suggestions: list[Suggestion]) -> str:
    lines = [
        f"This week's Deep Dives ({story_date})",
        f"Deep Dive: {normal.name} in {normal.biome}",
        f"Elite Deep Dive: {elite.name} in {elite.biome}",
        "",
        "Suggestions only, not official loadouts:",
    ]
    for s in suggestions:
        lines.append(f"- {s.klass}: {s.tip}")
    lines += [
        "",
        CREDIT,
        DISCLAIMER,
        "",
        " ".join(HASHTAGS),
    ]
    return "\n".join(lines)


def story_duration(story: Story) -> float:
    return story.hook_duration + sum(b.duration for b in story.beats) + story.end_duration


def build_script(story: Story) -> str:
    lines = [
        "ON-SCREEN SCRIPT",
        f"Window: {story.start_time} to {story.end_time}",
        "",
        f"0.0-{story.hook_duration:.1f}s  HOOK",
        story.hook.replace("\n", " / "),
        story.hook_sub,
        f"VO: {story.hook_voice}",
        "",
    ]
    t = story.hook_duration
    for i, beat in enumerate(story.beats, 1):
        lines.append(f"{t:.1f}-{t + beat.duration:.1f}s  BEAT {i}: {beat.title}")
        lines.append(beat.kicker)
        lines.append(f"VO: {beat.voice}")
        lines.append("")
        t += beat.duration
    lines += [
        f"{t:.1f}-{t + story.end_duration:.1f}s  END CARD",
        CREDIT,
        DISCLAIMER,
        f"VO: {story.end_voice}",
    ]
    return "\n".join(lines).strip() + "\n"


def build_story(db_path: Path, suggestions_path: Path | None = None) -> Story:
    conn = connect(db_path)
    try:
        dive = conn.execute(
            "SELECT * FROM deep_dives WHERE validated = 1 ORDER BY start_time DESC LIMIT 1"
        ).fetchone()
        if not dive:
            raise RuntimeError("no validated Deep Dive rotation in the database")
        normal = _load_dive(conn, dive["dive_id"], "Deep Dive")
        elite = _load_dive(conn, dive["dive_id"], "Elite Deep Dive")
    finally:
        conn.close()

    table = load_table(suggestions_path)
    suggestions = pick_suggestions([normal, elite], table, n=3)
    date_label = (dive["start_time"] or "")[:10]
    hook = "THIS WEEK'S\nDEEP DIVES"
    hook_sub = f"{normal.name}  ·  {elite.name}"
    import sys
    from pathlib import Path as _Path

    video = _Path(__file__).resolve().parents[2] / "video"
    if str(video) not in sys.path:
        sys.path.insert(0, str(video))
    from hostscript import drg_hook, drg_signoff, drg_tips

    hook_voice = (
        f"Alright miners, {normal.name} is the Deep Dive in the {normal.biome}. "
        + _short_stages(normal)
    )
    beats = [
        Beat(
            kind="normal",
            kicker="DEEP DIVE",
            title=normal.name.upper(),
            voice=(
                "Watch for "
                + next((s.warning for s in normal.stages if s.warning), "the warnings")
                + " along the way."
            ),
            duration=3.2,
            payload={"dive": normal},
        ),
        Beat(
            kind="elite",
            kicker="ELITE DEEP DIVE",
            title=elite.name.upper(),
            voice=f"Elite Deep Dive: {elite.name} in the {elite.biome}. " + _short_stages(elite),
            duration=4.0,
            payload={"dive": elite},
        ),
        Beat(
            kind="tips",
            kicker="SUGGESTIONS ONLY",
            title="LOADOUT NOTES",
            voice=(
                "Not official loadouts. "
                + " ".join(
                    f"{s.klass}, watch {s.because}."
                    for s in suggestions[:1]
                    if s.because and s.because != "general"
                )
            ),
            duration=3.4,
            payload={"suggestions": suggestions, "disclaimer": table.get("disclaimer")},
        ),
    ]
    story = Story(
        start_time=dive["start_time"],
        end_time=dive["end_time"],
        date_label=date_label,
        normal=normal,
        elite=elite,
        suggestions=suggestions,
        hook=hook,
        hook_sub=hook_sub,
        hook_voice=hook_voice,
        hook_duration=2.2,
        beats=beats,
        end_voice=drg_signoff(date_label),
        end_duration=2.2,
        caption=_caption(date_label, normal, elite, suggestions),
    )
    story.script = build_script(story)
    return story
