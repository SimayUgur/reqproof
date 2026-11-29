"""Importers turn source files into provisional requirements, stories and acceptance criteria.

Supported inputs:

* ``text``      — free-form notes, briefs, meeting transcripts, Markdown documents
* ``speckit``   — GitHub Spec Kit ``spec.md`` (``FR-001``/``SC-001`` items, Given/When/Then scenarios)
* ``openspec``  — OpenSpec ``spec.md`` (``### Requirement:`` + ``#### Scenario:`` with WHEN/THEN)
* ``gherkin``   — ``.feature`` files (scenarios become acceptance criteria; ID tags are preserved)

Importers never invent text: every requirement keeps the exact source sentence and its line span.
IDs are assigned later, centrally, so that they stay stable across runs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .lexicon import ACTOR_HINTS, CONSTRAINT_HEADINGS, NFR_CATEGORIES, NFR_HEADINGS
from .models import Origin, Priority, Requirement, RequirementKind, SourceRef
from .textutil import MODAL_PATTERN, normalize, split_sentences

TOKEN_ID = re.compile(r"^[A-Za-z]{1,8}-\d+(?:[-.][A-Za-z0-9]+)*$")


@dataclass
class ImportedStory:
    title: str
    actor: str
    capability: str
    benefit: str | None
    priority: Priority
    line: int
    file: str
    key: str  # importer-local key, e.g. "US1"


@dataclass
class ImportedCriterion:
    title: str
    given: list[str]
    when: list[str]
    then: list[str]
    file: str
    line: int
    ac_id: str | None = None
    requirement_refs: list[str] = field(default_factory=list)  # original IDs or "#<index>"
    story_key: str | None = None


@dataclass
class ImportResult:
    format: str
    requirements: list[Requirement] = field(default_factory=list)
    stories: list[ImportedStory] = field(default_factory=list)
    criteria: list[ImportedCriterion] = field(default_factory=list)
    questions: list[tuple[str, str, int]] = field(default_factory=list)  # (text, file, line)


# --------------------------------------------------------------------------- detection


def detect_format(path: str, text: str) -> str:
    suffix = Path(path).suffix.lower()
    if suffix == ".feature" or (
        re.search(r"^\s*Feature:", text, re.MULTILINE) and re.search(r"^\s*Scenario( Outline)?:", text, re.MULTILINE)
    ):
        return "gherkin"
    if re.search(r"^\s*###\s+Requirement:", text, re.MULTILINE):
        return "openspec"
    if re.search(r"\*\*(FR|SC)-\d{3}\*\*", text):
        return "speckit"
    return "text"


def import_source(path: str, text: str, fmt: str | None = None) -> ImportResult:
    fmt = fmt or detect_format(path, text)
    if fmt == "gherkin":
        return import_gherkin(path, text)
    if fmt == "openspec":
        return import_openspec(path, text)
    if fmt == "speckit":
        return import_speckit(path, text)
    return import_text(path, text)


# --------------------------------------------------------------------------- shared helpers

_SYSTEM_NOUNS = (
    "system",
    "app",
    "application",
    "platform",
    "service",
    "portal",
    "api",
    "website",
    "site",
    "tool",
    "product",
    "page",
    "dashboard",
    "backend",
    "frontend",
    "database",
    "it ",
    "solution",
    "software",
    "module",
    "feature",
    "form",
    "screen",
)
_USER_STORY = re.compile(
    r"^as an?\s+(?P<actor>[^,]+?),?\s+i\s+(?:want|need|would like)\s+(?:to\s+)?(?P<cap>.+?)"
    r"(?:,?\s+so that\s+(?P<benefit>.+?))?[.!]?$",
    re.IGNORECASE,
)
_FIRST_PERSON_ACTION = re.compile(r"^(i|i'll|i will|let me|let's|we'll|you'll|i can|i'd)\b", re.IGNORECASE)
_EARS = (
    ("complex", re.compile(r"^while\b.+,\s*when\b.+\b(shall|must)\b", re.IGNORECASE)),
    ("event-driven", re.compile(r"^when\b.+,\s*(the\s+)?[\w\s-]+?\b(shall|must)\b", re.IGNORECASE)),
    ("state-driven", re.compile(r"^while\b.+,\s*(the\s+)?[\w\s-]+?\b(shall|must)\b", re.IGNORECASE)),
    (
        "unwanted-behaviour",
        re.compile(r"^if\b.+,\s*(then\s+)?(the\s+)?[\w\s-]+?\b(shall|must)\b", re.IGNORECASE),
    ),
    ("optional-feature", re.compile(r"^where\b.+,\s*(the\s+)?[\w\s-]+?\b(shall|must)\b", re.IGNORECASE)),
    ("ubiquitous", re.compile(r"^the\s+[\w\s-]{1,40}?\b(shall|must)\b", re.IGNORECASE)),
)
_PLACEHOLDER = re.compile(r"\b(TBD|TBC|TBA|TODO|to be (?:decided|defined|confirmed|determined))\b", re.IGNORECASE)
_PERF_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(ms|milliseconds?|seconds?|s)\b|\bp9[59]\b", re.IGNORECASE)


def ears_pattern(text: str) -> str | None:
    clean = text.strip().strip("*").strip()
    for name, pattern in _EARS:
        if pattern.search(clean):
            return name
    return None


def priority_from_text(text: str) -> Priority:
    t = normalize(text)
    if re.search(r"\b(won't|will not have|out of scope|not in scope)\b", t):
        return Priority.WONT
    if re.search(r"\b(must|shall|is required to|are required to|has to|have to|needs? to|cannot|can't)\b", t):
        return Priority.MUST
    if re.search(r"\b(should|would like|wants? to|nice to have)\b", t):
        return Priority.SHOULD if "nice to have" not in t else Priority.COULD
    if re.search(r"\b(may|could|optional(ly)?)\b", t):
        return Priority.COULD
    return Priority.UNSPECIFIED


def categorize(text: str) -> str | None:
    t = f" {normalize(text)} "
    if _PERF_RE.search(t):
        return "performance"
    best, best_hits = None, 0
    for category, keywords in NFR_CATEGORIES.items():
        hits = sum(1 for k in keywords if k in t)
        if hits > best_hits:
            best, best_hits = category, hits
    return best


def classify_kind(text: str, section: str | None, category: str | None) -> RequirementKind:
    sec = normalize(section or "")
    if any(h in sec for h in CONSTRAINT_HEADINGS):
        return RequirementKind.CONSTRAINT
    if any(h in sec for h in NFR_HEADINGS):
        return RequirementKind.NON_FUNCTIONAL
    t = normalize(text)
    if re.search(r"\bmust (use|run on|be built (with|on)|be deployed|be hosted|be written in)\b", t):
        return RequirementKind.CONSTRAINT
    if category and "be able to" not in t:
        return RequirementKind.NON_FUNCTIONAL
    return RequirementKind.FUNCTIONAL


def extract_actor(text: str) -> str | None:
    story = _USER_STORY.match(text.strip())
    if story:
        return story.group("actor").strip()
    m = MODAL_PATTERN.search(text)
    subject = normalize(text[: m.start()]) if m else normalize(text[:60])
    for token in reversed(subject.split()):
        base = token[:-1] if token.endswith("s") and token[:-1] in ACTOR_HINTS else token
        if base in ACTOR_HINTS:
            return base
    return None


def _is_requirement_sentence(text: str) -> bool:
    t = text.strip()
    if len(t.split()) < 4 or t.endswith("?"):
        return False
    if _USER_STORY.match(t):
        return True
    if _FIRST_PERSON_ACTION.match(t):
        return False
    m = MODAL_PATTERN.search(t)
    if not m:
        return False
    modal = m.group(1).lower()
    subject = f" {normalize(t[: m.start()])} "
    if modal in {"shall", "must", "shall not", "must not", "is required to", "are required to"}:
        return True
    has_system = any(f" {n.strip()} " in subject or subject.endswith(f" {n.strip()} ") for n in _SYSTEM_NOUNS)
    has_actor = any(re.search(rf"\b{a}s?\b", subject) for a in ACTOR_HINTS)
    first_word = subject.split()[0] if subject.split() else ""
    if modal in {"should", "should not", "needs to", "need to", "has to", "have to"}:
        # Normative even without a known noun ("Reminders should ..."), unless it is an action item.
        return first_word not in {"i", "we", "you", "let's", "lets"} or has_system or has_actor
    if modal in {"may", "could"} and not (has_system or has_actor):
        return False
    if "be able to" in normalize(t) and (has_actor or has_system or subject.strip() in {"we", "they"}):
        return True
    return has_system or has_actor


def _clean(text: str) -> str:
    return text.strip().strip("*").replace("**", "").strip()


def _make_req(text: str, file: str, start: int, end: int, section: str | None, excerpt: str) -> Requirement:
    category = categorize(text)
    return Requirement(
        id="",
        text=text,
        kind=classify_kind(text, section, category),
        category=category,
        priority=priority_from_text(text),
        actor=extract_actor(text),
        ears_pattern=ears_pattern(text),
        section=section,
        source=SourceRef(file=file, line_start=start, line_end=end, excerpt=excerpt),
        origin=Origin.DETERMINISTIC,
    )


# --------------------------------------------------------------------------- text / transcripts


def import_text(path: str, text: str) -> ImportResult:
    result = ImportResult(format="text")
    for s in split_sentences(text):
        sentence = _clean(s.text)
        if not sentence:
            continue
        if sentence.endswith("?") and len(sentence.split()) >= 4:
            result.questions.append((sentence, path, s.line_start))
            continue
        if _PLACEHOLDER.search(sentence) and not _is_requirement_sentence(sentence):
            result.questions.append((f"Open item: {sentence}", path, s.line_start))
            continue
        if _is_requirement_sentence(sentence):
            req = _make_req(sentence, path, s.line_start, s.line_end, s.section, s.text)
            req.origin = Origin.DETERMINISTIC
            result.requirements.append(req)
    return result


# --------------------------------------------------------------------------- Spec Kit

_SK_ITEM = re.compile(r"^\s*[-*]\s*\*\*(?P<id>(?:FR|NFR|SC|REQ)-\d+)\*\*\s*:?\s*(?P<text>.+?)\s*$")
_SK_STORY = re.compile(
    r"^###\s+User Story\s+(?P<num>\d+)\s*[-–—:]\s*(?P<title>.+?)\s*(?:\(Priority:\s*(?P<p>P\d)\))?\s*$",
    re.IGNORECASE,
)
_SK_SCENARIO = re.compile(
    r"^\s*\d+\.\s*\*\*Given\*\*\s*(?P<g>.+?),?\s*\*\*When\*\*\s*(?P<w>.+?),?\s*\*\*Then\*\*\s*(?P<t>.+?)\s*$",
    re.IGNORECASE,
)
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*)$")
_P_MAP = {"P1": Priority.MUST, "P2": Priority.SHOULD}


def import_speckit(path: str, text: str) -> ImportResult:
    result = ImportResult(format="speckit")
    section: str | None = None
    story: ImportedStory | None = None
    scenario_seq = 0
    lines = text.splitlines()
    for idx, line in enumerate(lines, start=1):
        sm = _SK_STORY.match(line)
        if sm:
            p = sm.group("p")
            story = ImportedStory(
                title=sm.group("title").strip(),
                actor="user",
                capability=sm.group("title").strip(),
                benefit=None,
                priority=_P_MAP.get(p or "", Priority.COULD if p else Priority.UNSPECIFIED),
                line=idx,
                file=path,
                key=f"US{sm.group('num')}",
            )
            # The first narrative line after the heading is the story description.
            for nxt in lines[idx : idx + 4]:
                if nxt.strip() and not nxt.strip().startswith(("**", "#", "-")):
                    story.capability = nxt.strip()
                    break
            result.stories.append(story)
            scenario_seq = 0
            section = story.title
            continue
        hm = _HEADING.match(line)
        if hm:
            section = hm.group(1).strip()
            if not section.lower().startswith("user story"):
                story = None if line.startswith("## ") else story
            continue
        im = _SK_ITEM.match(line)
        if im:
            rid, body = im.group("id"), _clean(im.group("text"))
            req = _make_req(body, path, idx, idx, section, line.strip())
            req.original_id = rid
            req.origin = Origin.IMPORTED
            if rid.startswith("SC-"):
                req.kind = RequirementKind.NON_FUNCTIONAL
                req.tags.append("success-criterion")
            elif rid.startswith("NFR-"):
                req.kind = RequirementKind.NON_FUNCTIONAL
            result.requirements.append(req)
            continue
        sc = _SK_SCENARIO.match(line)
        if sc and story is not None:
            scenario_seq += 1
            result.criteria.append(
                ImportedCriterion(
                    title=f"{story.title} — scenario {scenario_seq}",
                    given=[_clean(sc.group("g"))],
                    when=[_clean(sc.group("w"))],
                    then=[_clean(sc.group("t"))],
                    file=path,
                    line=idx,
                    story_key=story.key,
                )
            )
            continue
        stripped = _clean(line.lstrip("-* "))
        if stripped.endswith("?") and len(stripped.split()) >= 4 and line.lstrip().startswith(("-", "*")):
            result.questions.append((stripped, path, idx))
    return result


# --------------------------------------------------------------------------- OpenSpec

_OS_REQ = re.compile(r"^\s*###\s+Requirement:\s*(?P<title>.+?)\s*$")
_OS_SCEN = re.compile(r"^\s*####\s+Scenario:\s*(?P<title>.+?)\s*$")
_OS_STEP = re.compile(r"^\s*[-*]\s*\*\*(?P<kw>GIVEN|WHEN|THEN|AND|BUT)\*\*\s*:?\s*(?P<text>.+?)\s*$", re.IGNORECASE)


def import_openspec(path: str, text: str) -> ImportResult:
    result = ImportResult(format="openspec")
    current_req_index: int | None = None
    req_lines: list[tuple[int, str]] = []
    title = ""
    crit: ImportedCriterion | None = None
    last_kw = "given"
    section: str | None = None

    def flush_req() -> None:
        nonlocal req_lines
        if current_req_index is None or not req_lines:
            return
        body = " ".join(t for _, t in req_lines).strip()
        req = result.requirements[current_req_index]
        req.text = _clean(body) or req.text
        refreshed = _make_req(req.text, path, req_lines[0][0], req_lines[-1][0], section, body)
        refreshed.original_id = title
        refreshed.origin = Origin.IMPORTED
        result.requirements[current_req_index] = refreshed
        req_lines = []

    for idx, line in enumerate(text.splitlines(), start=1):
        rm = _OS_REQ.match(line)
        if rm:
            flush_req()
            title = rm.group("title")
            placeholder = _make_req(title, path, idx, idx, section, line.strip())
            placeholder.original_id = title
            placeholder.origin = Origin.IMPORTED
            result.requirements.append(placeholder)
            current_req_index = len(result.requirements) - 1
            crit = None
            continue
        scm = _OS_SCEN.match(line)
        if scm:
            flush_req()
            crit = ImportedCriterion(
                title=scm.group("title"),
                given=[],
                when=[],
                then=[],
                file=path,
                line=idx,
                requirement_refs=[f"#{current_req_index}"] if current_req_index is not None else [],
            )
            result.criteria.append(crit)
            last_kw = "given"
            continue
        if line.startswith("## "):
            flush_req()
            section = line[3:].strip()
            current_req_index, crit = None, None
            continue
        step = _OS_STEP.match(line)
        if step and crit is not None:
            kw = step.group("kw").lower()
            kw = last_kw if kw in {"and", "but"} else kw
            getattr(crit, kw).append(_clean(step.group("text")))
            last_kw = kw
            continue
        if current_req_index is not None and crit is None and line.strip() and not line.startswith("#"):
            req_lines.append((idx, line.strip()))
    flush_req()
    return result


# --------------------------------------------------------------------------- Gherkin

_G_TAGS = re.compile(r"^\s*(@\S+(?:\s+@\S+)*)\s*$")
_G_FEATURE = re.compile(r"^\s*Feature:\s*(?P<title>.+?)\s*$")
_G_SCEN = re.compile(r"^\s*(?:Scenario|Scenario Outline|Example):\s*(?P<title>.+?)\s*$")
_G_STEP = re.compile(r"^\s*(?P<kw>Given|When|Then|And|But)\s+(?P<text>.+?)\s*$")
_AC_TAG = re.compile(r"^AC-[A-Za-z0-9]+-\d+$", re.IGNORECASE)


def import_gherkin(path: str, text: str) -> ImportResult:
    result = ImportResult(format="gherkin")
    feature_tags: list[str] = []
    pending_tags: list[str] = []
    crit: ImportedCriterion | None = None
    last_kw = "given"
    in_feature_desc = False
    desc: list[str] = []
    feature_line = 0
    for idx, line in enumerate(text.splitlines(), start=1):
        tm = _G_TAGS.match(line)
        if tm:
            pending_tags = [t[1:] for t in tm.group(1).split()]
            continue
        fm = _G_FEATURE.match(line)
        if fm:
            feature_tags, pending_tags = pending_tags, []
            in_feature_desc, feature_line = True, idx
            continue
        sm = _G_SCEN.match(line)
        if sm:
            in_feature_desc = False
            tags = feature_tags + pending_tags
            pending_tags = []
            ac_id = next((t.upper() for t in tags if _AC_TAG.match(t)), None)
            refs = [t.upper() for t in tags if TOKEN_ID.match(t) and not _AC_TAG.match(t)]
            crit = ImportedCriterion(
                title=sm.group("title"),
                given=[],
                when=[],
                then=[],
                file=path,
                line=idx,
                ac_id=ac_id,
                requirement_refs=refs,
            )
            result.criteria.append(crit)
            last_kw = "given"
            continue
        st = _G_STEP.match(line)
        if st and crit is not None:
            kw = st.group("kw").lower()
            kw = last_kw if kw in {"and", "but"} else kw
            getattr(crit, kw).append(st.group("text"))
            last_kw = kw
            continue
        if in_feature_desc and line.strip():
            desc.append(line.strip())
    if desc:
        story_text = " ".join(desc)
        m = re.search(
            r"as an?\s+(?P<actor>.+?)\s+i want\s+(?:to\s+)?(?P<cap>.+?)(?:\s+so that\s+(?P<ben>.+))?$",
            story_text,
            re.IGNORECASE,
        )
        if m:
            result.stories.append(
                ImportedStory(
                    title=m.group("cap")[:80],
                    actor=m.group("actor"),
                    capability=m.group("cap"),
                    benefit=m.group("ben"),
                    priority=Priority.UNSPECIFIED,
                    line=feature_line,
                    file=path,
                    key="FEATURE",
                )
            )
            for c in result.criteria:
                c.story_key = c.story_key or "FEATURE"
    return result
