"""The planning metadata of one visual decision (the spec's list), kept in the visual plan's JSON beside the existing fields."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class AssetView:
    """A library asset as the decision sees it: what it shows and whether its rights allow a film to use it."""

    code: str
    kind: str                        # photo | video | generated
    subject: str | None              # person | place | building | object | document | ...
    title: str
    entity: str | None               # the plan's entity key it was approved/verified for, when known
    verified: bool
    usable: bool                     # rights established AND approved for the render profile
    rights_status: str
    rights_note: str
    generated_category: str | None = None
    beats: list[str] = field(default_factory=list)    # beats whose requirements this asset was approved for
    draw_priority: int | None = None                  # the owner's priority order of person photos (the portrait drawing uses the same)
    source: str = ""
    licence: str = ""
    approval: str = ""                                # how its use is approved: the recorded editorial approval or the owner's package approval
    continuity_key: str | None = None


@dataclass
class Segment:
    """One narrative segment (a blueprint beat) with what the existing planner already knows about it."""

    segment_id: str
    scene_id: str
    speaker: str
    purpose: str
    summary: str
    visual_intent: str
    attention: str
    human_focus: str | None
    seconds: float
    entities: list[dict] = field(default_factory=list)       # [{key, type, name, role_needed, need}]
    existing_technique: str | None = None                    # a board card / timeline / map / document / quote the existing planners already give this segment
    variant: int = 0                                            # which of several pictures of one segment this is (angle, symbol)
    existing_layers: list[str] = field(default_factory=list)  # existing elements that run in this segment (board card, date overlay, map, portrait drawing)
    map_place: str | None = None
    date_text: str | None = None
    period: str | None = None
    people_names: list[str] = field(default_factory=list)       # every person of the case: never named in an image prompt
    region: str = ""                                           # the case's region, for a representative (illustrative) view
    setting: str | None = None                               # a place the evidence names, for a reconstruction
    verified_details: list[str] = field(default_factory=list)
    unknown_details: list[str] = field(default_factory=list)
    assets: list[AssetView] = field(default_factory=list)


@dataclass
class VisualDecision:
    segment_id: str
    scene_id: str
    speaker_id: str
    narrative_purpose: str
    selected_category: str                     # A B C D E F K
    category_name: str
    transparency_class: str
    visual_description: str
    selection_rationale: str
    authentic_availability: str                # none | unusable_rights | available
    source_references: list[str]
    verified_details: list[str]
    unknown_details: list[str]
    copyright_status: str
    reconstruction_status: str                 # not_applicable | needs_generation | reuse_existing
    required_disclosure: dict                  # {label_key, labels per language, ai_disclosure}
    existing_reusable_asset: str | None
    generation_requirements: dict | None
    animation_requirements: str
    continuity_requirements: dict
    estimated_generation_cost_eur: float
    existing_technique: str | None             # kept unchanged when set
    kept_unchanged: bool
    authentic_assets: list[dict] = field(default_factory=list)  # the authentic photos used (id, source, licence, approval), as a picture or as the base of a combination
    existing_layers: list[str] = field(default_factory=list)   # kept unchanged
    combination: dict | None = None            # {"base": category, "layers": [...], "mode": ...}
    sensitive: bool = False
    cost_step: str = "n/a"                     # which cost-aware shortcut applied
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)
