"""
Core: Storage Analyzer (MASVS-STORAGE) — first analyzer on the Finding model.

Static analysis of a decoded APK tree and/or extracted app data (.ab backup)
for insecure data-at-rest. Returns Finding objects, NOT flags/strings.

Zero-false-positive discipline (the "Cat" lesson):
  verified=True only with concrete evidence (manifest attribute / cleartext key+value).
  Heuristic hits (hardcoded key patterns) stay POTENTIAL, verified=False.

Checks:
  - android:allowBackup=true / absent  -> MASVS-STORAGE-2 (CWE-530)
  - android:debuggable=true            -> MASVS-CODE (CWE-489)
  - plaintext secrets in SharedPreferences -> MASVS-STORAGE-1 (CWE-312)
  - hardcoded secret patterns in code  -> MASVS-STORAGE-1 (CWE-798) [POTENTIAL]
"""
from __future__ import annotations
import re
from pathlib import Path
from typing import List, Optional
import xml.etree.ElementTree as ET

from core.finding import Finding, FindingReport, Severity, MASVS, Confidence

STRONG_SECRET = re.compile(r'(password|passwd|pwd|secret|private_?key|client_?secret|passphrase)', re.I)
WEAK_SECRET   = re.compile(r'(token|api_?key|access_?key|auth|credential|session|pin)', re.I)
CODE_SECRET_PATTERNS = [
    (re.compile(r'AKIA[0-9A-Z]{16}'), 'AWS Access Key ID'),
    (re.compile(r'-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----'), 'Private key block'),
    (re.compile(r'(?:api[_-]?key|secret|token)["\']?\s*[:=]\s*["\'][A-Za-z0-9/+_\-]{20,}["\']', re.I), 'Hardcoded secret assignment'),
]


class StorageAnalyzer:
    def __init__(self, target: str):
        self.target = Path(target)
        self.report = FindingReport(target=str(target))

    def _manifests(self) -> List[Path]:
        return [p for p in self.target.rglob("AndroidManifest.xml")
                if not (set(p.relative_to(self.target).parts) & {"original","build","unknown"})]

    def _pref_dirs(self) -> List[Path]:
        names = {"shared_prefs", "sp"}
        return [p for p in self.target.rglob("*") if p.is_dir() and p.name in names]

    def check_manifest(self) -> List[Finding]:
        out = []
        for mf in self._manifests():
            if mf.read_bytes()[:1] == bytes([3]): continue  # skip binary AXML manifest
            try:
                text = mf.read_text(errors="ignore")
            except Exception:
                continue
            rel = str(mf.relative_to(self.target))
            ab = re.search(r'android:allowBackup\s*=\s*"([^"]*)"', text)
            if ab is None or ab.group(1).lower() == "true":
                ev = f'android:allowBackup="{ab.group(1)}"' if ab else "android:allowBackup absent (defaults to true)"
                out.append(Finding(
                    title="App data extractable via backup (allowBackup enabled)",
                    category=MASVS.STORAGE, severity=Severity.MEDIUM, component=rel,
                    description="allowBackup is enabled (explicitly or by default). App data can be extracted via adb backup / cloud backup without root.",
                    evidence=ev,
                    poc="adb backup -f app.ab -noapk <package>  # then unpack the .ab",
                    impact="Sensitive app data (tokens, PII, DB) exposed through an unprotected backup.",
                    remediation='Set android:allowBackup="false", or define dataExtractionRules/fullBackupContent excluding sensitive files.',
                    masvs_control="MASVS-STORAGE-2", cwe="CWE-530", verified=True))
            dbg = re.search(r'android:debuggable\s*=\s*"([^"]*)"', text)
            if dbg and dbg.group(1).lower() == "true":
                out.append(Finding(
                    title="App is debuggable (android:debuggable=true)",
                    category=MASVS.CODE, severity=Severity.HIGH, component=rel,
                    description="Debuggable build allows attaching a debugger and run-as data access on non-rooted devices.",
                    evidence=f'android:debuggable="{dbg.group(1)}"',
                    poc="adb shell run-as <package> cat /data/data/<package>/...",
                    impact="Full runtime inspection and app-data theft without root.",
                    remediation="Ship release builds with debuggable=false (default).",
                    masvs_control="MASVS-CODE-4", cwe="CWE-489", verified=True))
        self.report.extend(out)
        return out

    def check_shared_prefs(self) -> List[Finding]:
        out = []
        for d in self._pref_dirs():
            for xml in d.glob("*.xml"):
                try:
                    root = ET.parse(xml).getroot()
                except Exception:
                    continue
                rel = str(xml.relative_to(self.target))
                for el in root.iter('string'):
                    name = el.get("name")
                    if not name:
                        continue
                    val = el.get("value") if el.get("value") is not None else (el.text or "")
                    val = (val or "").strip()
                    if not val:
                        continue
                    strong = bool(STRONG_SECRET.search(re.split(r'[./]', name)[-1]))
                    weak = bool(WEAK_SECRET.search(re.split(r'[./]', name)[-1]))
                    if not (strong or weak):
                        continue
                    sev = Severity.HIGH if strong else Severity.MEDIUM
                    out.append(Finding(
                        title=f"Plaintext sensitive value in SharedPreferences ({name})",
                        category=MASVS.STORAGE, severity=sev, component=rel,
                        description=f"Key '{name}' stored in cleartext in SharedPreferences XML.",
                        evidence=f'{name} = "{val[:60]}"',
                        poc=f"adb shell run-as <package> cat {rel}",
                        impact="Credential/secret theft on rooted device or via backup.",
                        remediation="Use EncryptedSharedPreferences (Jetpack Security) backed by Android Keystore.",
                        masvs_control="MASVS-STORAGE-1", mastg_test="MASTG-TEST-0001", cwe="CWE-312",
                        verified=True,
                        confidence=Confidence.CONFIRMED if strong else Confidence.LIKELY))
        self.report.extend(out)
        return out

    def check_hardcoded(self) -> List[Finding]:
        out = []
        exts = {".smali", ".java", ".kt", ".xml", ".json", ".properties"}
        for f in self.target.rglob("*"):
            if not f.is_file() or f.suffix not in exts:
                continue
            try:
                text = f.read_text(errors="ignore")
            except Exception:
                continue
            rel = str(f.relative_to(self.target))
            for pat, label in CODE_SECRET_PATTERNS:
                m = pat.search(text)
                if m:
                    out.append(Finding(
                        title=f"Possible hardcoded secret ({label})",
                        category=MASVS.STORAGE, severity=Severity.MEDIUM, component=rel,
                        description=f"Heuristic match for {label}. Needs manual confirmation (may be a placeholder/test value).",
                        evidence=m.group(0)[:80],
                        remediation="Remove hardcoded secrets; fetch at runtime / store in Keystore.",
                        masvs_control="MASVS-STORAGE-1", cwe="CWE-798",
                        verified=False, confidence=Confidence.POTENTIAL))
                    break
        self.report.extend(out)
        return out

    def run(self) -> FindingReport:
        self.check_manifest()
        self.check_shared_prefs()
        self.check_hardcoded()
        return self.report


def run_from_cli():
    import argparse
    from rich.console import Console
    from rich.table import Table
    c = Console()
    p = argparse.ArgumentParser(description="Storage analyzer (MASVS-STORAGE)")
    p.add_argument("--target", required=True, help="decoded APK dir or extracted app-data / .ab tree")
    p.add_argument("--json", default="reports/storage_findings.json")
    p.add_argument("--md", default="reports/storage_findings.md")
    a = p.parse_args()
    rep = StorageAnalyzer(a.target).run()
    t = Table(title=f"Storage findings — {a.target}")
    t.add_column("Severity"); t.add_column("Verified"); t.add_column("Title"); t.add_column("Component")
    for f in rep.findings:
        t.add_row(f.severity.value, "YES" if f.verified else "no", f.title, f.component)
    c.print(t)
    c.print(rep.summary())
    rep.to_json(a.json); rep.to_markdown(a.md)
    c.print(f"[green]Saved {a.json} / {a.md}[/green]")


if __name__ == "__main__":
    run_from_cli()
