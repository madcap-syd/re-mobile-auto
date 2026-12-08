"""
Core: Network Analyzer (MASVS-NETWORK) — Finding-model analyzer.
Static checks on a decoded APK: cleartext traffic, NSC misconfig, user-CA trust,
cleartext endpoint references. Zero-FP discipline (verified only on concrete config).

Calibrated on real HTB NSC: attribute may be 'cleartextTraffic' OR
'cleartextTrafficPermitted' — both are matched.
"""
from __future__ import annotations
import re
from pathlib import Path
from typing import List
import xml.etree.ElementTree as ET
from core.finding import Finding, FindingReport, Severity, MASVS, Confidence

NS_URL = re.compile(r'(schemas\.android\.com|www\.w3\.org|xml\.org|apache\.org|xmlpull\.org|java\.sun\.com|schemas\.microsoft\.com|purl\.org)', re.I)
HTTP_URL = re.compile(r'http://[A-Za-z0-9.\-_/:%?&=#~]+')


class NetworkAnalyzer:
    def __init__(self, target: str):
        self.target = Path(target)
        self.report = FindingReport(target=str(target))

    def _manifests(self) -> List[Path]:
        return [p for p in self.target.rglob("AndroidManifest.xml") if not (set(p.relative_to(self.target).parts) & {"original","build","unknown"})]

    def check_cleartext_manifest(self) -> List[Finding]:
        out = []
        for mf in self._manifests():
            try: text = mf.read_text(errors="ignore")
            except Exception: continue
            rel = str(mf.relative_to(self.target))
            m = re.search(r'android:usesCleartextTraffic\s*=\s*"([^"]*)"', text)
            if m and m.group(1).lower() == "true":
                out.append(Finding(
                    title="Cleartext traffic enabled (usesCleartextTraffic=true)",
                    category=MASVS.NETWORK, severity=Severity.MEDIUM, component=rel,
                    description="App permits cleartext (HTTP) traffic globally.",
                    evidence=f'android:usesCleartextTraffic="{m.group(1)}"',
                    poc="Intercept HTTP traffic with mitmproxy on the network path.",
                    impact="Eavesdropping / MITM on unencrypted traffic.",
                    remediation="Set usesCleartextTraffic=false; enforce HTTPS via NSC.",
                    masvs_control="MASVS-NETWORK-1", cwe="CWE-319", verified=True))
        self.report.extend(out); return out

    def check_nsc(self) -> List[Finding]:
        out = []
        for nsc in [p for p in self.target.rglob("network_security_config.xml") if not (set(p.relative_to(self.target).parts) & {"original","build","unknown"})]:
            rel = str(nsc.relative_to(self.target))
            try: root = ET.parse(nsc).getroot()
            except Exception: continue
            for bc in root.iter("base-config"):
                ct = bc.get("cleartextTrafficPermitted") or bc.get("cleartextTraffic")
                if ct and ct.lower() == "true":
                    out.append(Finding(
                        title="NSC permits cleartext traffic (base-config)",
                        category=MASVS.NETWORK, severity=Severity.MEDIUM, component=rel,
                        description="Network Security Config base-config allows cleartext for all domains.",
                        evidence=f'base-config cleartext="{ct}"',
                        poc="mitmproxy on HTTP traffic.",
                        impact="Global cleartext allowance -> MITM.",
                        remediation="Set cleartextTrafficPermitted=false in base-config.",
                        masvs_control="MASVS-NETWORK-1", cwe="CWE-319", verified=True))
                for cert in bc.iter("certificates"):
                    if (cert.get("src") or "").lower() == "user":
                        out.append(Finding(
                            title="NSC trusts user-added CAs in base-config",
                            category=MASVS.NETWORK, severity=Severity.HIGH, component=rel,
                            description="base-config trust-anchors include user CAs: a user-installed CA is trusted in production, enabling TLS MITM.",
                            evidence='<certificates src="user"/> inside <base-config>',
                            poc="Install a CA (Settings>Security>Install cert), intercept TLS with mitmproxy.",
                            impact="TLS interception with a user-installed certificate.",
                            remediation="Keep only system trust-anchors in base-config; move user trust to debug-overrides.",
                            masvs_control="MASVS-NETWORK-2", cwe="CWE-295", verified=True))
        self.report.extend(out); return out

    def check_cleartext_urls(self) -> List[Finding]:
        out, seen = [], set()
        exts = {".smali", ".java", ".kt", ".xml", ".json"}
        for f in self.target.rglob("*"):
            if not f.is_file() or f.suffix not in exts: continue
            try:
                if f.stat().st_size > 2_000_000: continue
                text = f.read_text(errors="ignore")
            except Exception: continue
            rel = str(f.relative_to(self.target))
            for m in HTTP_URL.finditer(text):
                url = m.group(0)
                if NS_URL.search(url): continue
                parts = url.split("/")
                host = parts[2] if len(parts) > 2 else url
                if host in seen: continue
                seen.add(host)
                out.append(Finding(
                    title=f"Cleartext HTTP endpoint reference ({host})",
                    category=MASVS.NETWORK, severity=Severity.LOW, component=rel,
                    description="http:// URL in code/resources. Confirm it is a real endpoint (not a namespace/placeholder).",
                    evidence=url[:100],
                    remediation="Use HTTPS for all endpoints.",
                    masvs_control="MASVS-NETWORK-1", cwe="CWE-319",
                    verified=False, confidence=Confidence.POTENTIAL))
        self.report.extend(out); return out

    def run(self) -> FindingReport:
        self.check_cleartext_manifest()
        self.check_nsc()
        self.check_cleartext_urls()
        return self.report


def run_from_cli():
    import argparse
    from rich.console import Console
    from rich.table import Table
    c = Console()
    p = argparse.ArgumentParser(description="Network analyzer (MASVS-NETWORK)")
    p.add_argument("--target", required=True)
    p.add_argument("--json", default="reports/network_findings.json")
    p.add_argument("--md", default="reports/network_findings.md")
    a = p.parse_args()
    rep = NetworkAnalyzer(a.target).run()
    t = Table(title=f"Network findings — {a.target}")
    t.add_column("Severity"); t.add_column("Verified"); t.add_column("Title"); t.add_column("Component")
    for f in rep.findings:
        t.add_row(f.severity.value, "YES" if f.verified else "no", f.title, f.component)
    c.print(t); c.print(rep.summary())
    rep.to_json(a.json); rep.to_markdown(a.md)
    c.print(f"[green]Saved {a.json} / {a.md}[/green]")


if __name__ == "__main__":
    run_from_cli()
