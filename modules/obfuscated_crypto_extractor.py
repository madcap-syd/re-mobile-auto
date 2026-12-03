#!/usr/bin/env python3
"""
Obfuscated APK Crypto Extractor Module v5
==========================================
Исправлен парсинг ключа: теперь парсит присваивания переменных и их использование отдельно.
"""

import os
import re
import json
import base64
import zipfile
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple, Optional, Any
from dataclasses import dataclass, field


@dataclass
class StringSource:
    name: str
    value: str
    source_file: str
    index: int


def extract_arraylist_strings(java_content: str) -> Optional[str]:
    add_pattern = r'arrayList\.add\("([^"]*)"\)'
    adds = re.findall(add_pattern, java_content)
    if not adds:
        return None
    get_match = re.search(r'arrayList\.get\((\d+)\)', java_content)
    if not get_match:
        return None
    index = int(get_match.group(1))
    if index < len(adds):
        return adds[index]
    return None


def find_string_sources_in_package(jadx_dir: Path, package_path: str, exclude_class: str = None) -> Dict[str, StringSource]:
    sources = {}
    package_dir = jadx_dir / "sources" / package_path.replace(".", "/")
    if not package_dir.exists():
        return sources
    for java_file in package_dir.glob("*.java"):
        class_name = java_file.stem
        if class_name == exclude_class:
            continue
        try:
            content = java_file.read_text(errors='ignore')
        except Exception:
            continue
        if 'ArrayList' not in content or 'arrayList.add(' not in content:
            continue
        value = extract_arraylist_strings(content)
        if value:
            sources[class_name] = StringSource(
                name=class_name, value=value,
                source_file=str(java_file),
                index=int(re.search(r'arrayList\.get\((\d+)\)', content).group(1))
            )
    return sources


def find_crypto_class(jadx_dir: Path) -> Optional[Dict[str, Any]]:
    for java_file in jadx_dir.rglob("*.java"):
        try:
            content = java_file.read_text(errors='ignore')
        except Exception:
            continue
        if 'SecretKeySpec' not in content:
            continue
        if 'Cipher.getInstance' not in content:
            continue
        if 'Base64.decode' not in content:
            continue
        rel_path = java_file.relative_to(jadx_dir / "sources")
        package_path = str(rel_path.parent).replace("/", ".")
        return {
            "file": str(java_file),
            "package": package_path,
            "class_name": java_file.stem,
            "content": content,
        }
    return None


def find_generator_class(jadx_dir: Path, crypto_package: str) -> Optional[Dict[str, Any]]:
    package_dir = jadx_dir / "sources" / crypto_package.replace(".", "/")
    if not package_dir.exists():
        return None
    for java_file in package_dir.glob("*.java"):
        try:
            content = java_file.read_text(errors='ignore')
        except Exception:
            continue
        has_builder = 'StringBuilder' in content or 'StringBuffer' in content
        has_append = '.append(' in content
        has_arraylist = 'ArrayList' in content
        if not (has_builder and has_append and has_arraylist):
            continue
        if 'SecretKeySpec' in content:
            continue
        return {
            "file": str(java_file),
            "class_name": java_file.stem,
            "content": content,
        }
    return None


def extract_all_arraylists(generator_content: str) -> Dict[str, List[str]]:
    lists = {}
    list_pattern = r'(arrayList\d*)\.add\("([^"]*)"\)'
    for match in re.finditer(list_pattern, generator_content):
        list_name = match.group(1)
        value = match.group(2)
        if list_name not in lists:
            lists[list_name] = []
        lists[list_name].append(value)
    return lists


def extract_append_args(generator_content: str) -> List[str]:
    args = []
    pattern = r'sb\.append\('
    for match in re.finditer(pattern, generator_content):
        start = match.end()
        depth = 1
        pos = start
        while pos < len(generator_content) and depth > 0:
            ch = generator_content[pos]
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
            pos += 1
        arg = generator_content[start:pos-1].strip()
        args.append(arg)
    return args


def reconstruct_encrypted_string(generator_content: str, sources: Dict[str, StringSource]) -> Optional[str]:
    parts = []
    args = extract_append_args(generator_content)
    all_lists = extract_all_arraylists(generator_content)
    
    for arg in args:
        lit_match = re.match(r'"([^"]*)"', arg)
        if lit_match:
            parts.append(lit_match.group(1))
            continue
        src_match = re.match(r'(\w)\.a\(\)', arg)
        if src_match:
            class_name = src_match.group(1)
            if class_name in sources:
                parts.append(sources[class_name].value)
            else:
                print(f"  [!] Источник '{class_name}' не найден")
                return None
            continue
        arr_match = re.search(r'(arrayList\d*)\.get\((\d+)\)', arg)
        if arr_match:
            list_name = arr_match.group(1)
            idx = int(arr_match.group(2))
            if list_name in all_lists and idx < len(all_lists[list_name]):
                parts.append(all_lists[list_name][idx])
            continue
    
    return ''.join(parts) if parts else None


def reconstruct_key(crypto_content: str, sources: Dict[str, StringSource]) -> Optional[str]:
    """
    Парсит ключ в два этапа:
    1. Находит присваивания: char charAtN = X.a().charAt(M);
    2. Находит использования: String.valueOf(charAtN).toLowerCase() или String.valueOf(charAtN)
    """
    # Этап 1: Парсим присваивания переменных
    # Паттерн: char charAtN = X.a().charAt(M);
    var_pattern = r'char\s+(charAt\d*)\s*=\s*(\w)\.a\(\)\.charAt\((\d+)\)\s*;'
    var_assignments = {}
    for match in re.finditer(var_pattern, crypto_content):
        var_name = match.group(1)
        class_name = match.group(2)
        char_index = int(match.group(3))
        
        if class_name not in sources:
            print(f"  [!] Источник '{class_name}' не найден")
            return None
        
        source_value = sources[class_name].value
        if char_index >= len(source_value):
            print(f"  [!] Индекс {char_index} вне диапазона для '{class_name}' ({source_value})")
            return None
        
        var_assignments[var_name] = source_value[char_index]
    
    if not var_assignments:
        return None
    
    # Этап 2: Парсим использования переменных в SecretKeySpec конструкторе
    # Паттерн: String.valueOf(charAtN) или String.valueOf(charAtN).toLowerCase()
    usage_pattern = r'String\.valueOf\((charAt\d*)\)(\.toLowerCase\(\))?'
    key_chars = []
    for match in re.finditer(usage_pattern, crypto_content):
        var_name = match.group(1)
        is_lower = match.group(2) is not None
        
        if var_name not in var_assignments:
            print(f"  [!] Переменная '{var_name}' не найдена в присваиваниях")
            return None
        
        char = var_assignments[var_name]
        if is_lower:
            char = char.lower()
        
        key_chars.append(char)
    
    return ''.join(key_chars) if key_chars else None


def reconstruct_algorithm(generator_content: str, sources: Dict[str, StringSource]) -> str:
    method_b_pattern = r'public\s+static\s+String\s+b\(\)\s*\{([^}]+)\}'
    method_match = re.search(method_b_pattern, generator_content, re.DOTALL)
    if not method_match:
        return "AES"
    method_body = method_match.group(1)
    charat_pattern = r'(\w)\.a\(\)\.charAt\((\d+)\)'
    matches = list(re.finditer(charat_pattern, method_body))
    if not matches:
        return "AES"
    algo_chars = []
    for match in matches:
        class_name = match.group(1)
        char_index = int(match.group(2))
        if class_name not in sources:
            continue
        source_value = sources[class_name].value
        if char_index < len(source_value):
            algo_chars.append(source_value[char_index])
    return ''.join(algo_chars) if algo_chars else "AES"


def decrypt_flag(encrypted_b64: str, key: str, algorithm: str) -> Optional[str]:
    from Crypto.Cipher import AES
    try:
        encrypted_bytes = base64.b64decode(encrypted_b64)
    except Exception as e:
        print(f"  [!] Ошибка base64: {e}")
        return None
    key_bytes = key.encode('utf-8')
    modes_to_try = []
    if 'ECB' in algorithm.upper():
        modes_to_try.append(("ECB", AES.MODE_ECB, None))
    elif 'CBC' in algorithm.upper():
        modes_to_try.append(("CBC", AES.MODE_CBC, b'\x00' * 16))
    else:
        modes_to_try.append(("ECB", AES.MODE_ECB, None))
        modes_to_try.append(("CBC", AES.MODE_CBC, b'\x00' * 16))
    for mode_name, mode, iv in modes_to_try:
        try:
            if mode == AES.MODE_ECB:
                cipher = AES.new(key_bytes, mode)
            else:
                cipher = AES.new(key_bytes, mode, iv)
            decrypted = cipher.decrypt(encrypted_bytes)
            last_byte = decrypted[-1]
            if 0 < last_byte <= 16 and all(b == last_byte for b in decrypted[-last_byte:]):
                decrypted = decrypted[:-last_byte]
            flag = decrypted.decode('utf-8')
            if all(32 <= ord(c) < 127 or c in '\n\r\t' for c in flag):
                return flag
        except Exception:
            continue
    return None


class ObfuscatedCryptoExtractor:
    def __init__(self, apk_path: str, output_dir: str = None):
        self.apk_path = Path(apk_path)
        self.output_dir = Path(output_dir) if output_dir else self.apk_path.parent / "obfuscated_analysis"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.jadx_dir = self.output_dir / "jadx"
        self.extract_dir = self.output_dir / "extracted"

    def analyze(self) -> Dict:
        print(f"\n{'='*70}")
        print(f"  Obfuscated APK Crypto Extractor v5")
        print(f"  Target: {self.apk_path}")
        print(f"{'='*70}\n")
        self._extract_apk()
        self._decompile_with_jadx()
        crypto_class = find_crypto_class(self.jadx_dir)
        print(f"\n[1/4] Crypto Class: {'Found' if crypto_class else 'Not found'}")
        if crypto_class:
            print(f"  Package: {crypto_class['package']}")
            print(f"  File: {crypto_class['file']}")
        generator_class = None
        if crypto_class:
            generator_class = find_generator_class(self.jadx_dir, crypto_class['package'])
        print(f"\n[2/4] Generator Class: {'Found' if generator_class else 'Not found'}")
        if generator_class:
            print(f"  File: {generator_class['file']}")
        sources = {}
        if crypto_class:
            exclude = generator_class['class_name'] if generator_class else None
            sources = find_string_sources_in_package(self.jadx_dir, crypto_class['package'], exclude)
        print(f"\n[3/4] String Sources Found: {len(sources)}")
        for name, src in sorted(sources.items()):
            print(f"  {name}.a() = \"{src.value}\" (index {src.index})")
        print(f"\n[4/4] Reconstruction")
        if not sources or not crypto_class or not generator_class:
            print(f"  [-] Недостаточно данных")
            return {"success": False, "error": "Missing components"}
        encrypted = reconstruct_encrypted_string(generator_class['content'], sources)
        print(f"  Encrypted: {encrypted}")
        key = reconstruct_key(crypto_class['content'], sources)
        print(f"  Key: {key}")
        algorithm = reconstruct_algorithm(generator_class['content'], sources)
        print(f"  Algorithm: {algorithm}")
        flag = None
        if encrypted and key:
            flag = decrypt_flag(encrypted, key, algorithm)
        result = {
            "success": flag is not None,
            "flag": flag,
            "sources": {name: src.value for name, src in sources.items()},
            "encrypted_string": encrypted,
            "key": key,
            "algorithm": algorithm,
        }
        if flag:
            print(f"\n{'🚩'*20}")
            print(f"  ФЛАГ: {flag}")
            print(f"{'🚩'*20}")
        else:
            print(f"\n  [-] Не удалось дешифровать")
        result_path = self.output_dir / "analysis.json"
        with open(result_path, 'w') as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"\n[*] Результаты: {result_path}")
        return result

    def _extract_apk(self):
        print(f"[*] Извлечение APK в {self.extract_dir}")
        if not self.extract_dir.exists():
            with zipfile.ZipFile(self.apk_path, 'r') as z:
                z.extractall(self.extract_dir)
        else:
            print(f"    (уже извлечён)")

    def _decompile_with_jadx(self):
        if self.jadx_dir.exists():
            print(f"[*] JADX output уже существует")
            return
        print(f"[*] Декомпиляция через jadx...")
        jadx_cmd = f"jadx -d {self.jadx_dir} {self.apk_path} 2>&1"
        result = subprocess.run(jadx_cmd, shell=True, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"[-] jadx ошибка: {result.stderr[:200]}")
        else:
            print(f"[+] JADX завершена")


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Obfuscated APK Crypto Extractor')
    parser.add_argument('apk', help='Путь к APK')
    parser.add_argument('-o', '--output', help='Директория для результатов')
    args = parser.parse_args()
    extractor = ObfuscatedCryptoExtractor(args.apk, args.output)
    result = extractor.analyze()
    if result.get('success'):
        print(f"\n✅ Флаг: {result['flag']}")
    else:
        print(f"\n❌ Ошибка: {result.get('error')}")


if __name__ == '__main__':
    main()
