"""
core/apk_classifier.py
Определяет тип APK: standard, flutter, obfuscated
"""
from pathlib import Path
from typing import Dict, List
from rich.console import Console

console = Console()


def classify_apk(unpacked_dir: Path, jadx_dir: Path = None) -> Dict:
    """
    Классифицирует APK по типу.
    Возвращает: {"type": "standard|flutter|obfuscated", "details": {...}}
    """
    classification = {
        "type": "standard",
        "details": {},
    }
    
    # Проверяем Flutter признаки
    kernel_blob = unpacked_dir / "assets" / "flutter_assets" / "kernel_blob.bin"
    isolate_snapshot = unpacked_dir / "assets" / "flutter_assets" / "isolate_snapshot_data"
    libapp_so = list(unpacked_dir.rglob("libapp.so"))
    
    if kernel_blob.exists() or isolate_snapshot.exists():
        classification["type"] = "flutter"
        classification["details"]["kernel_blob"] = str(kernel_blob) if kernel_blob.exists() else None
        classification["details"]["isolate_snapshot"] = str(isolate_snapshot) if isolate_snapshot.exists() else None
        classification["details"]["libapp_so"] = [str(p) for p in libapp_so]
        console.print("[cyan][*][/cyan] Flutter APK detected!")
        if kernel_blob.exists():
            console.print(f"  [dim]kernel_blob.bin: {kernel_blob.stat().st_size} bytes[/dim]")
        return classification
    
    # Проверяем обфускацию (если есть jadx output)
    if jadx_dir and jadx_dir.exists():
        obfuscated_signs = _check_obfuscation(jadx_dir)
        if obfuscated_signs["is_obfuscated"]:
            classification["type"] = "obfuscated"
            classification["details"] = obfuscated_signs
            console.print("[cyan][*][/cyan] Obfuscated APK detected!")
            console.print(f"  [dim]Crypto classes: {obfuscated_signs.get('crypto_classes', [])}[/dim]")
            console.print(f"  [dim]String sources: {obfuscated_signs.get('string_sources_count', 0)}[/dim]")
            return classification
    
    console.print("[dim][*] Standard APK detected[/dim]")
    return classification


def _check_obfuscation(jadx_dir: Path) -> Dict:
    """
    Проверяет признаки обфускации:
    - Короткие имена пакетов (a, b, c)
    - ArrayList.add + get паттерн
    - SecretKeySpec + Cipher + Base64
    """
    signs = {
        "is_obfuscated": False,
        "short_packages": [],
        "crypto_classes": [],
        "string_sources_count": 0,
    }
    
    # Считаем короткие пакеты
    packages = set()
    for java_file in jadx_dir.rglob("*.java"):
        rel = java_file.relative_to(jadx_dir / "sources")
        if len(rel.parts) >= 2:
            pkg = rel.parts[0]
            if len(pkg) <= 2:
                packages.add(pkg)
    
    signs["short_packages"] = list(packages)
    
    # Ищем крипто-классы и источники строк
    import re
    crypto_pattern = re.compile(r'(SecretKeySpec|Cipher\.getInstance|Base64\.decode)')
    arraylist_pattern = re.compile(r'arrayList\.add\(')
    
    for java_file in jadx_dir.rglob("*.java"):
        try:
            content = java_file.read_text(errors='ignore')
        except Exception:
            continue
        
        # Проверяем крипто-класс
        crypto_matches = crypto_pattern.findall(content)
        if len(crypto_matches) >= 2:  # Минимум 2 признака
            signs["crypto_classes"].append(str(java_file.relative_to(jadx_dir)))
        
        # Проверяем источник строк
        if arraylist_pattern.search(content):
            signs["string_sources_count"] += 1
    
    # Определяем обфускацию
    if signs["crypto_classes"] and signs["string_sources_count"] >= 3:
        signs["is_obfuscated"] = True
    
    return signs

def _check_dotnet_maui(unpacked_dir: Path) -> Dict:
    """Detect .NET MAUI / Xamarin applications"""
    signs = {}
    
    # Check for XABA assembly store
    blob_files = list(unpacked_dir.rglob("libassemblies.*.blob.so"))
    if blob_files:
        signs['dotnet_maui'] = True
        signs['assembly_blob'] = str(blob_files[0].relative_to(unpacked_dir))
    
    # Check for AOT compiled DLLs
    aot_files = list(unpacked_dir.rglob("libaot-*.dll.so"))
    if aot_files:
        signs['aot_compiled'] = True
        signs['aot_count'] = len(aot_files)
    
    # Check for Xamarin/Mono runtime
    mono_files = list(unpacked_dir.rglob("libmonosgen-*.so"))
    if mono_files:
        signs['xamarin_runtime'] = True
    
    # Check for vault.dat (common in CTF challenges)
    vault_files = list(unpacked_dir.rglob("vault.dat"))
    if vault_files:
        signs['vault_dat'] = True
        signs['vault_path'] = str(vault_files[0].relative_to(unpacked_dir))
    
    return signs
