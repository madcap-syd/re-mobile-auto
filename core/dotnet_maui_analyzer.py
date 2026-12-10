"""
Core: .NET MAUI / Xamarin Analyzer
"""
from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.finding import Finding, FindingReport, Severity, MASVS, Confidence
from core.dotnet_analyzer import extract_assemblies

class DotNetMauiAnalyzer:
    def __init__(self, target: str):
        self.target = Path(target)
        self.report = FindingReport(target=str(target))

    def analyze(self) -> FindingReport:
        # 1. Check for XABA blob
        blobs = list(self.target.rglob("libassemblies.*.blob.so"))
        if blobs:
            self.report.add(Finding(
                title="Xamarin/MAUI Assembly Store detected",
                category=MASVS.CODE,
                severity=Severity.INFO,
                component=str(blobs[0].relative_to(self.target)),
                description="App uses XABA assembly store format (.NET MAUI 9+). Managed DLLs are embedded in ELF.",
                evidence=str(blobs[0].name),
                masvs_control="MASVS-CODE-1",
                verified=True
            ))
            # Auto-extract
            out_dir = self.target / "extracted_dlls"
            try:
                extracted = extract_assemblies(str(blobs[0]), str(out_dir))
                self.report.add(Finding(
                    title="Managed assemblies extracted from XABA",
                    category=MASVS.CODE,
                    severity=Severity.INFO,
                    component=str(blobs[0].relative_to(self.target)),
                    description=f"Successfully extracted {len(extracted)} DLLs for static analysis.",
                    evidence=f"Output: {out_dir.name}",
                    verified=True
                ))
            except Exception as e:
                self.report.add(Finding(
                    title="XABA extraction failed",
                    category=MASVS.CODE,
                    severity=Severity.MEDIUM,
                    component=str(blobs[0].relative_to(self.target)),
                    description=f"Failed to parse XABA store: {e}",
                    verified=False,
                    confidence=Confidence.POTENTIAL
                ))

        # 2. Check for vault.dat or custom payloads
        vaults = list(self.target.rglob("vault.dat"))
        if vaults:
            self.report.add(Finding(
                title="Custom payload file detected (vault.dat)",
                category=MASVS.STORAGE,
                severity=Severity.MEDIUM,
                component=str(vaults[0].relative_to(self.target)),
                description="App loads a custom 'vault.dat' file, likely containing encrypted configuration or flags.",
                evidence=f"Size: {vaults[0].stat().st_size} bytes",
                masvs_control="MASVS-STORAGE-1",
                verified=True
            ))

        # 3. Check for AOT
        aots = list(self.target.rglob("libaot-*.dll.so"))
        if aots:
            self.report.add(Finding(
                title="AOT Compiled DLLs detected",
                category=MASVS.CODE,
                severity=Severity.INFO,
                component="lib/",
                description=f"Found {len(aots)} AOT-compiled libraries. Primary logic may be in native code.",
                evidence=f"Sample: {aots[0].name}",
                verified=True
            ))

        return self.report

if __name__ == "__main__":
    import argparse
    from rich.console import Console
    from rich.table import Table
    
    parser = argparse.ArgumentParser(description=".NET MAUI Analyzer")
    parser.add_argument("--target", required=True, help="Decoded APK directory")
    args = parser.parse_args()
    
    console = Console()
    report = DotNetMauiAnalyzer(args.target).analyze()
    
    table = Table(title=f".NET MAUI Findings — {args.target}")
    table.add_column("Severity")
    table.add_column("Verified")
    table.add_column("Title")
    table.add_column("Component")
    
    for f in report.findings:
        table.add_row(f.severity.value, "YES" if f.verified else "no", f.title, f.component)
    
    console.print(table)
    console.print(report.summary())
    
    report.to_json("reports/dotnet_findings.json")
    report.to_markdown("reports/dotnet_findings.md")
    console.print("[green][+] Saved to reports/dotnet_findings.*[/green]")
