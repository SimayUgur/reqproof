"""Deterministic user-story and acceptance-criteria drafting.

Drafts are produced from the requirement text itself (EARS clauses, measurable thresholds,
input/validation cues). They are marked ``needs_review=True``: they are a starting point for a
human or an LLM refinement step, never a silent final answer.
"""

from __future__ import annotations

import re

from .importers import ImportedCriterion, ImportedStory
from .models import (
    AcceptanceCriterion,
    Origin,
    Priority,
    Requirement,
    RequirementKind,
    UserStory,
)
from .textutil import quantities

_EVENT = re.compile(
    r"^when\s+(?P<trigger>.+?),\s*(?:the\s+)?(?P<subject>[\w\s-]+?)\s+(?:shall|must|should)\s+"
    r"(?P<response>.+?)\.?$",
    re.IGNORECASE,
)
_STATE = re.compile(
    r"^while\s+(?P<state>.+?),\s*(?:the\s+)?(?P<subject>[\w\s-]+?)\s+(?:shall|must|should)\s+"
    r"(?P<response>.+?)\.?$",
    re.IGNORECASE,
)
_UNWANTED = re.compile(
    r"^if\s+(?P<cond>.+?),\s*(?:then\s+)?(?:the\s+)?(?P<subject>[\w\s-]+?)\s+"
    r"(?:shall|must|should)\s+(?P<response>.+?)\.?$",
    re.IGNORECASE,
)
_GENERIC = re.compile(
    r"^(?P<subject>.+?)\s+(?:shall|must|should|will|needs? to|has to|have to|is required to|"
    r"are required to)\s+(?:be able to\s+)?(?P<response>.+?)\.?$",
    re.IGNORECASE,
)
_STORY = re.compile(
    r"^as an?\s+(?P<actor>[^,]+?),?\s+i\s+(?:want|need|would like)\s+(?:to\s+)?(?P<cap>.+?)"
    r"(?:,?\s+so that\s+(?P<benefit>.+?))?[.!]?$",
    re.IGNORECASE,
)
_INPUT_CUES = re.compile(
    r"\b(enter|submit|upload|input|form|field|register|sign up|book|create|update|pay|"
    r"email address|phone number)\b",
    re.IGNORECASE,
)


def _short(text: str, n: int = 70) -> str:
    text = text.strip().rstrip(".")
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def _actor_for(req: Requirement) -> str:
    return req.actor or "user"


_MEASURE_UNITS = {"ms", "s", "%", "minute", "hour", "day", "request", "rps", "user", "concurrent", "gb", "mb"}
_ADVERBS = {"only", "always", "never", "automatically", "also", "immediately", "still"}


def third_person(phrase: str) -> str:
    """'send a reminder' -> 'sends a reminder'; 'not allow x' -> 'does not allow x'."""
    head, _, rest = phrase.strip().partition(" ")
    low = head.lower()
    if low in _ADVERBS and rest:
        return f"{head} {third_person(rest)}"
    if low == "not":
        return f"does not {rest}".strip()
    if low in {"be", "have"}:
        return f"{'is' if low == 'be' else 'has'} {rest}".strip()
    if low.endswith(("s", "sh", "ch", "x", "z", "o")):
        verb = head + "es"
    elif low.endswith("y") and len(low) > 1 and low[-2] not in "aeiou":
        verb = head[:-1] + "ies"
    else:
        verb = head + "s"
    return f"{verb} {rest}".strip()


def _lower_first(text: str) -> str:
    first = text.split(" ", 1)[0]
    if first.isupper() and len(first) > 1:
        return text
    return text[:1].lower() + text[1:]


def _actor_np(subject: str) -> str | None:
    """'Patients' -> 'a patient', 'The receptionist' -> 'the receptionist'; None for non-actors."""
    words = subject.lower().split()
    if not words:
        return None
    head = words[-1]
    from .lexicon import ACTOR_HINTS

    singular = head[:-1] if head.endswith("s") and head[:-1] in ACTOR_HINTS else head
    if singular not in ACTOR_HINTS:
        return None
    if singular != head:  # plural subject -> generic singular
        return f"a {' '.join([*words[:-1], singular])}".replace("a all ", "a ").replace("a the ", "a ")
    return " ".join(words) if words[0] in {"the", "a", "an", "each", "every"} else f"the {' '.join(words)}"


def draft_criteria(req: Requirement) -> list[tuple[str, list[str], list[str], list[str], str]]:
    """Return (title, given, when, then, kind) drafts for a requirement."""
    text = req.text.strip()
    drafts: list[tuple[str, list[str], list[str], list[str], str]] = []
    if m := _STORY.match(text):
        actor, cap = m.group("actor").strip(), m.group("cap").strip().rstrip(".")
        drafts.append(
            (
                f"{actor[0].upper()}{actor[1:]} can {_short(cap, 50)}",
                [f"the {actor} is using the system"],
                [f"the {actor} tries to {cap}"],
                [f"the {actor} can {cap}"],
                "positive",
            )
        )
    elif m := _EVENT.match(text):
        drafts.append(
            (
                f"Responds when {_short(m.group('trigger'), 50)}",
                ["the system is operating normally"],
                [m.group("trigger").strip()],
                [f"the {m.group('subject').strip()} {third_person(m.group('response').strip())}"],
                "positive",
            )
        )
    elif m := _STATE.match(text):
        drafts.append(
            (
                f"Behaviour while {_short(m.group('state'), 50)}",
                [m.group("state").strip()],
                ["the relevant operation is performed"],
                [f"the {m.group('subject').strip()} {third_person(m.group('response').strip())}"],
                "positive",
            )
        )
    elif m := _UNWANTED.match(text):
        drafts.append(
            (
                f"Handles {_short(m.group('cond'), 50)}",
                ["the system is operating normally"],
                [m.group("cond").strip()],
                [f"the {m.group('subject').strip()} {third_person(m.group('response').strip())}"],
                "negative",
            )
        )
    elif m := _GENERIC.match(text):
        subject, response = m.group("subject").strip(), m.group("response").strip()
        actor = _actor_np(subject)
        if actor is None:
            subj = _lower_first(subject)
            given = ["the system is operating normally"]
            when = ["the operation covered by this requirement is performed"]
            then = [f"{subj} {third_person(response)}"]
        else:
            given = [f"{actor} is using the system"]
            when = [f"{actor} tries to {response}"]
            then = [f"{actor} can {response}"]
        drafts.append((_short(response[0].upper() + response[1:], 70), given, when, then, "positive"))
    else:
        drafts.append(
            (
                _short(text),
                ["the system is operating normally"],
                [f"the behaviour described in {req.id} is exercised"],
                [text.rstrip(".")],
                "positive",
            )
        )

    q = [(v, u) for v, u in quantities(text) if u in _MEASURE_UNITS]
    if req.kind is RequirementKind.NON_FUNCTIONAL and q:
        value, unit = q[0]
        label = req.category or "quality"
        measurement = (
            f"Meets the {label} threshold ({value:g} {unit})",
            ["a production-like environment and an agreed measurement method"],
            [f"the {label} of the system is measured as described in {req.id}"],
            [f"the result satisfies: {text.rstrip('.')}"],
            "measurement",
        )
        drafts = [measurement]  # a measurable NFR is verified by measurement, not by a behaviour scenario
    if req.kind is RequirementKind.FUNCTIONAL and _INPUT_CUES.search(text) and drafts[0][4] != "negative":
        drafts.append(
            (
                "Rejects invalid input",
                ["the system is operating normally"],
                [f"invalid or incomplete data is provided for the operation in {req.id}"],
                [
                    "the operation is rejected with a clear error message",
                    "no partial or inconsistent data is stored",
                ],
                "negative",
            )
        )
    return drafts


def build_stories_and_criteria(
    reqs: list[Requirement],
    imported_stories: list[ImportedStory],
    imported_criteria: list[ImportedCriterion],
    resolve_ref: dict[str, str],
    previous_ac_ids: dict[tuple[str, str], str] | None = None,
) -> tuple[list[UserStory], list[AcceptanceCriterion]]:
    """Create stories and ACs.

    * Imported scenarios keep their text (and their IDs when they carry one).
    * Every functional/NFR requirement without an imported scenario gets drafted criteria.
    * One story per functional requirement (or per imported story).
    """
    previous_ac_ids = previous_ac_ids or {}
    stories: list[UserStory] = []
    criteria: list[AcceptanceCriterion] = []
    used_ac: set[str] = set()
    story_by_key: dict[str, UserStory] = {}

    for idx, s in enumerate(imported_stories, start=1):
        imported = UserStory(
            id=f"US-{idx:03d}",
            title=s.title,
            actor=s.actor,
            capability=s.capability,
            benefit=s.benefit,
            priority=s.priority,
            origin=Origin.IMPORTED,
        )
        stories.append(imported)
        story_by_key[f"{s.file}::{s.key}"] = imported

    covered: set[str] = set()
    seq_by_owner: dict[str, int] = {}
    for c in imported_criteria:
        req_ids = [resolve_ref[r] for r in c.requirement_refs if r in resolve_ref]
        owner_story = story_by_key.get(f"{c.file}::{c.story_key}") if c.story_key else None
        owner = req_ids[0] if req_ids else (owner_story.id if owner_story else "GEN")
        ac_id = c.ac_id
        if not ac_id or ac_id in used_ac:
            seq_by_owner[owner] = seq_by_owner.get(owner, 0) + 1
            ac_id = _ac_id(owner, seq_by_owner[owner])
            while ac_id in used_ac:
                seq_by_owner[owner] += 1
                ac_id = _ac_id(owner, seq_by_owner[owner])
        used_ac.add(ac_id)
        criteria.append(
            AcceptanceCriterion(
                id=ac_id,
                title=c.title,
                requirement_ids=req_ids,
                story_id=owner_story.id if owner_story else None,
                given=c.given,
                when=c.when,
                then=c.then,
                kind="imported",
                origin=Origin.IMPORTED,
                needs_review=False,
            )
        )
        covered.update(req_ids)
        if owner_story:
            owner_story.acceptance_criteria.append(ac_id)
            owner_story.requirement_ids.extend(r for r in req_ids if r not in owner_story.requirement_ids)

    next_story = len(stories) + 1
    for req in reqs:
        if req.priority is Priority.WONT or req.kind is RequirementKind.CONSTRAINT or req.id in covered:
            continue
        story: UserStory | None = None
        if req.kind is RequirementKind.FUNCTIONAL:
            m = _STORY.match(req.text.strip())
            capability = m.group("cap").strip().rstrip(".") if m else req.text.strip().rstrip(".")
            story = UserStory(
                id=f"US-{next_story:03d}",
                title=_short(capability, 60),
                actor=(m.group("actor") if m else _actor_for(req)),
                capability=capability,
                benefit=(m.group("benefit") if m else None),
                requirement_ids=[req.id],
                priority=req.priority,
                origin=Origin.DETERMINISTIC,
            )
            next_story += 1
            stories.append(story)
        for n, (title, given, when, then, kind) in enumerate(draft_criteria(req), start=1):
            ac_id = previous_ac_ids.get((req.id, title.lower())) or _ac_id(req.id, n)
            while ac_id in used_ac:
                n += 100
                ac_id = _ac_id(req.id, n)
            used_ac.add(ac_id)
            criteria.append(
                AcceptanceCriterion(
                    id=ac_id,
                    title=title,
                    requirement_ids=[req.id],
                    story_id=story.id if story else None,
                    given=given,
                    when=when,
                    then=then,
                    kind=kind,
                    origin=Origin.DETERMINISTIC,
                    needs_review=True,
                )
            )
            if story:
                story.acceptance_criteria.append(ac_id)
    return stories, criteria


def _ac_id(owner: str, n: int) -> str:
    m = re.fullmatch(r"REQ-(\d+)", owner)
    key = m.group(1) if m else owner.replace("-", "")
    return f"AC-{key}-{n:02d}"
