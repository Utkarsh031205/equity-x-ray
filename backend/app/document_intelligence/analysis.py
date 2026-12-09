"""Deterministic document analysis: type classification, fiscal-year detection, disclosure location,
and page-bounded chunking (chunks never cross pages, so every citation maps to an exact page)."""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass

from app.document_intelligence.extraction import PageText

DOC_TYPES = ("annual_report", "quarterly_results", "auditor_report", "corporate_announcement",
             "financial_disclosure", "other")

_SIGNALS = {
    "annual_report": [r"annual report", r"directors'? report", r"board'?s report",
                      r"management discussion and analysis", r"corporate governance report",
                      r"business responsibility"],
    "quarterly_results": [r"quarter ended", r"unaudited (standalone |consolidated )?financial results",
                          r"statement of (standalone|consolidated) (un)?audited results", r"limited review"],
    "auditor_report": [r"independent auditor'?s report", r"basis for (qualified )?opinion", r"key audit matters"],
    "corporate_announcement": [r"regulation 30", r"intimation", r"disclosure under", r"outcome of (the )?board meeting",
                               r"stock exchange"],
    "financial_disclosure": [r"shareholding pattern", r"related party transactions? disclosure",
                             r"statement of deviation", r"credit rating"],
}


def classify(pages: list[PageText]) -> tuple[str, float]:
    text = " ".join(p.text for p in pages[:15]).lower()
    scores = Counter()
    for dtype, pats in _SIGNALS.items():
        for pat in pats:
            scores[dtype] += len(re.findall(pat, text))
    if not scores or max(scores.values()) == 0:
        return "other", 0.0
    # Annual reports contain the auditor's report; prefer annual_report for long documents with AR signals.
    if scores["annual_report"] and len(pages) >= 5:
        scores["annual_report"] += scores["auditor_report"]
    best, val = scores.most_common(1)[0]
    total = sum(scores.values())
    return best, round(val / total, 2)


def detect_fiscal_year(pages: list[PageText]) -> int | None:
    text = " ".join(p.text for p in pages[:10])
    years = re.findall(r"(?:year|period) ended\s+(?:on\s+)?31(?:st)?\s+march,?\s+(20\d{2})", text, re.I)
    years += [f"20{y}" for y in re.findall(r"\bFY\s?-?(?:20)?(\d{2})\b", text)]
    years += re.findall(r"\bfinancial year 20\d{2}\s*[-–]\s*(?:20)?(\d{2,4})\b", text, re.I)
    norm = []
    for y in years:
        y = str(y)
        norm.append(int(y if len(y) == 4 else "20" + y[-2:]))
    norm = [y for y in norm if 2000 <= y <= 2100]
    return Counter(norm).most_common(1)[0][0] if norm else None


_DISCLOSURES = {
    "auditor_opinion": r"\b(qualified opinion|adverse opinion|disclaimer of opinion|unmodified opinion|"
                       r"opinion\s+in our opinion)",
    "emphasis_of_matter": r"emphasis of matter",
    "going_concern": r"material uncertainty related to going concern|going concern",
    "key_audit_matter": r"key audit matters?",
    "contingent_liabilities": r"contingent liabilit(y|ies)",
    "related_party": r"related part(y|ies)",
    "risk_factor": r"risks? and concerns|risk factors|principal risks",
    "pledge": r"pledge[d]?|encumbrance",
}


def _opinion_kind(snippet: str) -> str | None:
    s = snippet.lower()
    for k in ("adverse opinion", "disclaimer of opinion", "qualified opinion", "unmodified opinion"):
        if k in s:
            return k.replace(" opinion", "").replace("disclaimer of", "disclaimer")
    return None


@dataclass
class Disclosure:
    disclosure_type: str
    page_number: int
    excerpt: str
    attributes: dict


def find_disclosures(pages: list[PageText], max_per_type: int = 12) -> list[Disclosure]:
    out: list[Disclosure] = []
    counts: Counter = Counter()
    for p in pages:
        for dtype, pat in _DISCLOSURES.items():
            if counts[dtype] >= max_per_type:
                continue
            m = re.search(pat, p.text, re.I)
            if not m:
                continue
            start, end = max(0, m.start() - 120), min(len(p.text), m.end() + 400)
            while start > 0 and not p.text[start - 1].isspace():  # snap to word boundaries
                start -= 1
            while end < len(p.text) and not p.text[end].isspace():
                end += 1
            excerpt = re.sub(r"\s+", " ", p.text[start:end]).strip()
            attrs: dict = {"match": m.group(0)}
            if dtype == "auditor_opinion":
                kind = _opinion_kind(p.text)
                if kind:
                    attrs["opinion"] = kind
            out.append(Disclosure(dtype, p.page_number, excerpt, attrs))
            counts[dtype] += 1
    return out


@dataclass
class Chunk:
    chunk_index: int
    page_start: int
    page_end: int
    section_title: str | None
    text: str
    content_hash: str


_HEADING = re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+)?[A-Z][A-Za-z0-9&'’,()/\- ]{3,90}$")


def _heading_level(line: str) -> int:
    """0 = not a heading, 1 = major (mostly upper-case), 2 = sub-heading (Title Case)."""
    if not _is_heading(line):
        return 0
    letters = [c for c in line if c.isalpha()]
    return 1 if sum(c.isupper() for c in letters) / len(letters) > 0.6 else 2


def _is_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 90 or s.endswith((".", ",", ";", ":")):
        return False
    letters = [c for c in s if c.isalpha()]
    if not letters:
        return False
    upper_ratio = sum(c.isupper() for c in letters) / len(letters)
    significant = [w for w in re.findall(r"[A-Za-z][A-Za-z'’]*", s) if len(w) > 3]
    titleish = bool(significant) and all(w[0].isupper() for w in significant)
    return bool(_HEADING.match(s)) and (upper_ratio > 0.6 or titleish)


def _boilerplate_lines(pages: list[PageText]) -> set[str]:
    """Running headers/footers: lines (digits normalised) that repeat on more than half of the pages."""
    if len(pages) < 3:
        return set()
    freq: Counter = Counter()
    for p in pages:
        freq.update({re.sub(r"\d+", "#", ln.strip()) for ln in p.text.splitlines() if ln.strip()})
    return {ln for ln, n in freq.items() if n > len(pages) / 2}


def chunk_pages(pages: list[PageText], target: int = 1200, overlap: int = 150) -> list[Chunk]:
    chunks: list[Chunk] = []
    section: str | None = None
    major: str | None = None
    boiler = _boilerplate_lines(pages)
    for p in pages:
        if not p.text.strip():
            continue
        paras: list[tuple[str | None, str]] = []
        buf: list[str] = []
        for line in p.text.splitlines():
            if re.sub(r"\d+", "#", line.strip()) in boiler:
                continue
            level = _heading_level(line) if len(line.strip()) > 3 else 0
            if level:
                if buf:
                    paras.append((section, " ".join(buf)))
                    buf = []
                if level == 1:
                    major = section = line.strip()
                else:  # keep the parent heading so "Emphasis of Matter" stays tied to the auditor's report
                    section = f"{major} › {line.strip()}" if major else line.strip()
                continue
            if line.strip():
                buf.append(line.strip())
            elif buf:
                paras.append((section, " ".join(buf)))
                buf = []
        if buf:
            paras.append((section, " ".join(buf)))
        cur, cur_sec = "", None
        for sec, para in paras:
            if cur and (len(cur) + len(para) > target or sec != cur_sec):
                chunks.append(_mk(len(chunks), p.page_number, cur_sec, cur))
                cur = cur[-overlap:] if sec == cur_sec else ""
            cur_sec = sec
            while len(para) > target:  # very long paragraph: hard split on sentence boundary
                cut = para.rfind(". ", 0, target)
                cut = cut + 1 if cut > target // 2 else target
                chunks.append(_mk(len(chunks), p.page_number, sec, (cur + " " + para[:cut]).strip()))
                cur, para = "", para[cut:].strip()
            cur = (cur + " " + para).strip()
        if cur:
            chunks.append(_mk(len(chunks), p.page_number, cur_sec, cur))
    return chunks


def _mk(i: int, page: int, sec: str | None, text: str) -> Chunk:
    return Chunk(i, page, page, sec, text, hashlib.sha256(text.encode()).hexdigest())
