"""
Core: Finding model — the professional pentest data contract for re-mobile-auto.

Every analyzer returns Finding objects (NOT flags/strings). A Finding is a
verified security issue with evidence, PoC, severity and remediation, aligned
with OWASP MASVS v2 / MASTG and bug-bounty report standards.

Design principle (the "Cat" lesson): ZERO false positives.
verified=True only with concrete evidence; heuristic hits stay POTENTIAL.
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Optional, List
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter
import json, hashlib


class Severity(str, Enum):
    CRITICAL = "Critical"; HIGH = "High"; MEDIUM = "Medium"; LOW = "Low"; INFO = "Info"
    @property
    def rank(self) -> int:
        return {"Critical": 4, "High": 3, "Medium": 2, "Low": 1, "Info": 0}[self.value]


class Confidence(str, Enum):
    CONFIRMED = "confirmed"   # verified with concrete evidence / PoC
    LIKELY    = "likely"      # strong signal, needs manual confirmation
    POTENTIAL = "potential"   # heuristic hit, unverified — NOT a reportable vuln


class MASVS(str, Enum):
    STORAGE = "MASVS-STORAGE"; CRYPTO = "MASVS-CRYPTO"; AUTH = "MASVS-AUTH"
    NETWORK = "MASVS-NETWORK"; PLATFORM = "MASVS-PLATFORM"; CODE = "MASVS-CODE"
    RESILIENCE = "MASVS-RESILIENCE"; PRIVACY = "MASVS-PRIVACY"


@dataclass
class Finding:
    title: str
    category: MASVS
    severity: Severity
    component: str
    description: str
    evidence: str = ""
    poc: str = ""
    impact: str = ""
    remediation: str = ""
    masvs_control: str = ""
    mastg_test: str = ""
    cwe: str = ""
    cvss_vector: str = ""
    cvss_score: Optional[float] = None
    confidence: Confidence = Confidence.POTENTIAL
    verified: bool = False
    references: List[str] = field(default_factory=list)
    id: str = ""
    created_at: str = ""

    def __post_init__(self):
        if isinstance(self.category, str):   self.category = MASVS(self.category)
        if isinstance(self.severity, str):   self.severity = Severity(self.severity)
        if isinstance(self.confidence, str): self.confidence = Confidence(self.confidence)
        if self.verified:
            self.confidence = Confidence.CONFIRMED
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
        if not self.id:
            basis = f"{self.category.value}|{self.title}|{self.component}"
            self.id = hashlib.sha1(basis.encode()).hexdigest()[:12]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["category"]   = self.category.value
        d["severity"]   = self.severity.value
        d["confidence"] = self.confidence.value
        return d


class FindingReport:
    """Aggregates findings, dedups by id, sorts by severity, exports JSON + MD."""
    def __init__(self, target: str = ""):
        self.target = target
        self._findings: dict[str, Finding] = {}

    def add(self, f: Finding):
        ex = self._findings.get(f.id)
        if ex is None or (f.verified, f.severity.rank) > (ex.verified, ex.severity.rank):
            self._findings[f.id] = f

    def extend(self, fs):
        for f in fs: self.add(f)

    @property
    def findings(self) -> List[Finding]:
        return sorted(self._findings.values(),
                      key=lambda f: (not f.verified, -f.severity.rank, f.category.value))

    def summary(self) -> dict:
        c = Counter(f.severity.value for f in self.findings if f.verified)
        return {s.value: c.get(s.value, 0) for s in Severity}

    def to_json(self, path: str) -> str:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        data = {"target": self.target,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "summary": self.summary(),
                "findings": [f.to_dict() for f in self.findings]}
        Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False))
        return path

    def to_markdown(self, path: str) -> str:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        L = [f"# Mobile Pentest Report — {self.target}",
             f"_Generated: {datetime.now(timezone.utc).isoformat()}_", "", "## Summary (verified)", ""]
        L += [f"- **{k}**: {v}" for k, v in self.summary().items()]
        L += ["", "## Findings", ""]
        for i, f in enumerate(self.findings, 1):
            tag = "VERIFIED" if f.verified else f.confidence.value.upper()
            L += [f"### {i}. [{f.severity.value}] {f.title}  `{tag}`",
                  f"- **MASVS**: {f.masvs_control or f.category.value} | **CWE**: {f.cwe or 'N/A'} | **MASTG**: {f.mastg_test or 'N/A'}",
                  f"- **Component**: `{f.component}`", "",
                  f"**Description:** {f.description}", ""]
            if f.evidence:     L += ["**Evidence:**", "```", f.evidence, "```", ""]
            if f.poc:          L += ["**PoC / Reproduction:**", "```", f.poc, "```", ""]
            if f.impact:       L += [f"**Impact:** {f.impact}", ""]
            if f.remediation:  L += [f"**Remediation:** {f.remediation}", ""]
            if f.references:   L += ["**References:** " + ", ".join(f.references), ""]
            L += ["---", ""]
        Path(path).write_text("\n".join(L))
        return path
