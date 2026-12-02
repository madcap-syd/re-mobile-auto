#!/usr/bin/env python3
"""
Flutter APK Crypto Extractor Module v2
=======================================
Автоматически извлекает крипто-компоненты из Flutter APK.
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
from enum import Enum


class LanguageSemantics(Enum):
    DART_UNSIGNED = "dart_unsigned"
    JAVA_SIGNED = "java_signed"
    C_UNSIGNED = "c_unsigned"


@dataclass
class CryptoComponent:
    name: str
    language: LanguageSemantics
    key: bytes
    iv: bytes
    source_file: str
    key_length: int = 8
    iv_length: int = 4
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict:
        return {
            "name": self.name,
            "language": self.language.value,
            "key": self.key.hex(),
            "iv": self.iv.hex(),
            "source_file": self.source_file,
            "metadata": self.metadata,
        }


@dataclass
class EncryptedPayload:
    ciphertext: bytes
    base64: str
    mode: str = "CBC"
    source: str = ""

    def to_dict(self) -> Dict:
        return {
            "ciphertext_hex": self.ciphertext.hex(),
            "base64": self.base64,
            "mode": self.mode,
            "source": self.source,
        }


# ============================================================================
# Побитовые операции
# ============================================================================

def rR_unsigned(v: int, c: int) -> int:
    v &= 0xFF
    return ((v >> c) | (v << (8 - c))) & 0xFF


def rR_signed(v: int, c: int) -> int:
    if v >= 128:
        v_signed = v - 256
    else:
        v_signed = v
    result = (v_signed >> c) | (v_signed << (8 - c))
    return result & 0xFF


def tB(i: List[int], p: List[int], signed: bool = False, rotate: int = 3) -> bytes:
    result = []
    for j in range(len(i)):
        xored = i[j] ^ p[j % len(p)]
        if signed:
            rotated = rR_signed(xored, rotate)
        else:
            rotated = rR_unsigned(xored, rotate)
        result.append(rotated)
    return bytes(result)


def det_shuffle(inp: List[int], shift: int) -> List[int]:
    return [inp[(i + shift) % len(inp)] for i in range(len(inp))]


def parse_signed_byte_array(values_str: str) -> List[int]:
    values = []
    for token in values_str.split(','):
        token = token.strip()
        if not token:
            continue
        try:
            values.append(int(token))
        except ValueError:
            # Base64.padSymbol = '=' = 61
            if 'padSymbol' in token or 'Base64' in token:
                values.append(61)
            # Пропускаем другие константы
            continue
    return values


# ============================================================================
# Java анализ
# ============================================================================

def extract_byte_arrays_from_java(content: str) -> Dict[str, List[int]]:
    arrays = {}
    pattern = r'byte\[\]\s+(\w+)\s*=\s*\{([^}]+)\}'
    for match in re.finditer(pattern, content):
        name = match.group(1)
        values = parse_signed_byte_array(match.group(2))
        if values:
            arrays[name] = values
    return arrays


def extract_tb_calls_from_static_block(content: str) -> List[Tuple[str, str, str]]:
    """
    Извлекает вызовы tB() из static блока.
    Возвращает список (result_var, input_var, pattern_var).
    
    Пример: parttwo_1 = piecesof.tB(bArr3, bArr);
    -> ('parttwo_1', 'bArr3', 'bArr')
    """
    calls = []
    # Ищем: var = XXX.tB(input, pattern);
    pattern = r'(\w+)\s*=\s*(?:INSTANCE|piecesof|piecesOf)?\.?tB\(\s*(\w+)\s*,\s*(\w+)\s*\)'
    for match in re.finditer(pattern, content):
        result_var = match.group(1)
        input_var = match.group(2)
        pattern_var = match.group(3)
        calls.append((result_var, input_var, pattern_var))
    return calls


def is_crypto_class(content: str) -> bool:
    has_rR = bool(re.search(r'(?:private|public)\s+(?:final\s+)?byte\s+rR\s*\(', content))
    has_tB = bool(re.search(r'(?:private|public)\s+(?:final\s+)?byte\[\]\s+tB\s*\(', content))
    return has_rR and has_tB


# ============================================================================
# Native анализ
# ============================================================================

def find_rodata_section(so_file: Path) -> Tuple[Optional[int], Optional[int]]:
    try:
        result = subprocess.run(
            ["readelf", "-S", str(so_file)],
            capture_output=True, text=True, timeout=10
        )
        for line in result.stdout.split('\n'):
            if '.rodata' in line:
                parts = line.split()
                for i, part in enumerate(parts):
                    if part == '.rodata':
                        try:
                            offset = int(parts[i+2], 16)
                            size = int(parts[i+3], 16)
                            return offset, size
                        except (ValueError, IndexError):
                            continue
    except Exception as e:
        print(f"    [-] readelf ошибка: {e}")
    return None, None


def find_crypto_blocks_in_rodata(rodata: bytes) -> Optional[Tuple[bytes, bytes, bytes, bytes]]:
    """
    Ищет 4 блока крипто-данных в .rodata.
    
    Структура (Jigsaw):
    - input_32 (32 bytes) по смещению 0
    - input_16 (16 bytes) по смещению 32
    - key_16 (16 bytes) по смещению 48
    - key_32 (32 bytes) по смещению 64
    
    Всего 96 байт.
    """
    if len(rodata) < 96:
        return None
    
    # Пробуем найти 4 блока подряд
    # Паттерн: первый блок начинается с 0x01-0x05 (input_32)
    for start in range(0, len(rodata) - 96 + 1):
        input_32 = rodata[start:start+32]
        input_16 = rodata[start+32:start+48]
        key_16 = rodata[start+48:start+64]
        key_32 = rodata[start+64:start+96]
        
        # Проверяем паттерны
        if (0x01 <= input_32[0] <= 0x05 and
            0xa0 <= input_16[0] <= 0xa5 and
            0x1a <= key_16[0] <= 0x1f and
            0x5a <= key_32[0] <= 0x5f):
            return (input_32, key_32, input_16, key_16)
    
    # Альтернатива: ищем по известным смещениям (x86 .so)
    if len(rodata) >= 96:
        input_32 = rodata[0:32]
        input_16 = rodata[32:48]
        key_16 = rodata[48:64]
        key_32 = rodata[64:96]
        
        if (any(b != 0 for b in input_32) and
            any(b != 0 for b in input_16) and
            any(b != 0 for b in key_16) and
            any(b != 0 for b in key_32)):
            return (input_32, key_32, input_16, key_16)
    
    return None


# ============================================================================
# Главный анализатор
# ============================================================================

class FlutterAPKAnalyzer:
    def __init__(self, apk_path: str, output_dir: str = None):
        self.apk_path = Path(apk_path)
        self.output_dir = Path(output_dir) if output_dir else self.apk_path.parent / "analysis"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        self.dart_components: List[CryptoComponent] = []
        self.java_components: List[CryptoComponent] = []
        self.native_components: List[CryptoComponent] = []
        self.payload: Optional[EncryptedPayload] = None
        
        self.extract_dir = self.output_dir / "extracted"
        self.jadx_dir = self.output_dir / "jadx"
    
    def analyze(self) -> Dict:
        print(f"\n{'='*70}")
        print(f"  Flutter APK Crypto Extractor v2")
        print(f"  Target: {self.apk_path}")
        print(f"{'='*70}\n")
        
        self._extract_apk()
        self._analyze_dart_kernel()
        self._analyze_java_dex()
        self._analyze_native_so()
        self._find_encrypted_payload()
        result = self._decrypt_flag()
        self._save_results(result)
        
        return result
    
    def _extract_apk(self):
        print(f"[*] Извлечение APK в {self.extract_dir}")
        if not self.extract_dir.exists():
            with zipfile.ZipFile(self.apk_path, 'r') as z:
                z.extractall(self.extract_dir)
        else:
            print(f"    (уже извлечён)")
    
    def _analyze_dart_kernel(self):
        print(f"\n{'─'*70}")
        print(f"  [1/4] Dart Kernel Analysis")
        print(f"{'─'*70}")
        
        kernel_path = self.extract_dir / "assets" / "flutter_assets" / "kernel_blob.bin"
        if not kernel_path.exists():
            print(f"[-] kernel_blob.bin не найден")
            return
        
        with open(kernel_path, 'rb') as f:
            kernel_data = f.read()
        
        print(f"[*] Размер kernel: {len(kernel_data)} байт")
        
        # Извлекаем _hardcodedKey и _hardcodedIV
        key_pattern = rb'_hardcodedKey\s*=\s*List<int>\.generate\(\s*(\d+)\s*,\s*\(i\)\s*=>\s*\(i\s*\+\s*(\d+)\)\s*%\s*256'
        iv_pattern = rb'_hardcodedIV\s*=\s*List<int>\.generate\(\s*(\d+)\s*,\s*\(i\)\s*=>\s*\(i\s*\+\s*(\d+)\)\s*%\s*256'
        
        hk_match = re.search(key_pattern, kernel_data)
        hv_match = re.search(iv_pattern, kernel_data)
        
        if not (hk_match and hv_match):
            print(f"[-] _hardcodedKey/_hardcodedIV не найдены")
            return
        
        hk_len, hk_offset = int(hk_match.group(1)), int(hk_match.group(2))
        hv_len, hv_offset = int(hv_match.group(1)), int(hv_match.group(2))
        
        print(f"[+] _hardcodedKey: length={hk_len}, offset={hk_offset}")
        print(f"[+] _hardcodedIV:  length={hv_len}, offset={hv_offset}")
        
        # Извлекаем shifts
        key_shift_match = re.search(rb'_deterministicShuffle\(\s*_hardcodedKey\s*,\s*(\d+)\s*\)', kernel_data)
        iv_shift_match = re.search(rb'_deterministicShuffle\(\s*_hardcodedIV\s*,\s*(\d+)\s*\)', kernel_data)
        
        key_shift = int(key_shift_match.group(1)) if key_shift_match else 5
        iv_shift = int(iv_shift_match.group(1)) if iv_shift_match else 3
        
        print(f"[+] key shift: {key_shift}, iv shift: {iv_shift}")
        
        # Извлекаем sublist размеры
        key_sublist = re.search(rb'partoneData\[\s*[\'"]key[\'"]\s*\]\s*!\s*\.sublist\(\s*0\s*,\s*(\d+)\s*\)', kernel_data)
        iv_sublist = re.search(rb'partoneData\[\s*[\'"]iv[\'"]\s*\]\s*!\s*\.sublist\(\s*0\s*,\s*(\d+)\s*\)', kernel_data)
        
        key_take = int(key_sublist.group(1)) if key_sublist else 8
        iv_take = int(iv_sublist.group(1)) if iv_sublist else 4
        
        # Генерируем и shuffle
        hardcoded_key = [(i + hk_offset) % 256 for i in range(hk_len)]
        hardcoded_iv = [(i + hv_offset) % 256 for i in range(hv_len)]
        
        shuffled_key = det_shuffle(hardcoded_key, key_shift)
        shuffled_iv = det_shuffle(hardcoded_iv, iv_shift)
        
        component = CryptoComponent(
            name="partone",
            language=LanguageSemantics.DART_UNSIGNED,
            key=bytes(shuffled_key[:key_take]),
            iv=bytes(shuffled_iv[:iv_take]),
            source_file=str(kernel_path),
            key_length=key_take,
            iv_length=iv_take,
            metadata={
                "hardcoded_key_len": hk_len,
                "hardcoded_key_offset": hk_offset,
                "hardcoded_iv_len": hv_len,
                "hardcoded_iv_offset": hv_offset,
                "key_shift": key_shift,
                "iv_shift": iv_shift,
            }
        )
        self.dart_components.append(component)
        print(f"[+] ✅ Dart component: key={component.key.hex()}, iv={component.iv.hex()}")
        
        # Ищем encrypted payload
        enc_match = re.search(rb"_encryptedFlagBase64\s*=\s*'([A-Za-z0-9+/]+=*)'", kernel_data)
        if enc_match:
            b64 = enc_match.group(1).decode()
            self.payload = EncryptedPayload(
                ciphertext=base64.b64decode(b64),
                base64=b64,
                mode="CBC",
                source=str(kernel_path),
            )
            print(f"[+] ✅ Encrypted payload: {b64[:60]}...")
    
    def _analyze_java_dex(self):
        print(f"\n{'─'*70}")
        print(f"  [2/4] Java/Kotlin Dex Analysis")
        print(f"{'─'*70}")
        
        if not self.jadx_dir.exists():
            print(f"[*] Декомпиляция через jadx...")
            jadx_cmd = f"jadx -d {self.jadx_dir} {self.apk_path} 2>&1"
            result = subprocess.run(jadx_cmd, shell=True, capture_output=True, text=True)
            if result.returncode != 0:
                print(f"[-] jadx ошибка: {result.stderr[:200]}")
                return
        
        java_files = list(self.jadx_dir.rglob("*.java"))
        print(f"[*] Найдено {len(java_files)} Java файлов")
        
        crypto_classes = []
        for java_file in java_files:
            try:
                content = java_file.read_text(errors='ignore')
            except Exception:
                continue
            
            if is_crypto_class(content):
                crypto_classes.append((java_file, content))
        
        print(f"[*] Крипто-классов: {len(crypto_classes)}")
        
        for java_file, content in crypto_classes:
            print(f"[+] Crypto class: {java_file.name}")
            
            # Извлекаем byte массивы
            arrays = extract_byte_arrays_from_java(content)
            print(f"    Массивы: {list(arrays.keys())}")
            
            # Извлекаем вызовы tB() из static блока
            tb_calls = extract_tb_calls_from_static_block(content)
            print(f"    Вызовы tB: {tb_calls}")
            
            if not tb_calls:
                print(f"    [-] Вызовы tB не найдены")
                continue
            
            # Обрабатываем каждый вызов tB
            for result_var, input_var, pattern_var in tb_calls:
                if input_var not in arrays or pattern_var not in arrays:
                    print(f"    [-] Массивы {input_var}/{pattern_var} не найдены")
                    continue
                
                input_vals = arrays[input_var]
                pattern_vals = arrays[pattern_var]
                
                print(f"    [*] {result_var} = tB({input_var}({len(input_vals)}), {pattern_var}({len(pattern_vals)}))")
                
                # Вычисляем с Java signed семантикой
                result = tB(input_vals, pattern_vals, signed=True, rotate=3)
                print(f"    [+] Result: {result.hex()}")
                
                # Определяем это key или iv по имени результата
                if '1' in result_var or 'key' in result_var.lower():
                    key_slice = 8
                    component_key = result[:key_slice]
                    # Сохраняем для later
                    if not hasattr(self, '_java_key'):
                        self._java_key = component_key
                else:
                    iv_slice = 4
                    component_iv = result[:iv_slice]
                    if not hasattr(self, '_java_iv'):
                        self._java_iv = component_iv
            
            # Создаём компонент если есть и key и iv
            if hasattr(self, '_java_key') and hasattr(self, '_java_iv'):
                component = CryptoComponent(
                    name="parttwo",
                    language=LanguageSemantics.JAVA_SIGNED,
                    key=self._java_key,
                    iv=self._java_iv,
                    source_file=str(java_file),
                    key_length=8,
                    iv_length=4,
                    metadata={
                        "tb_calls": tb_calls,
                        "arrays": {k: v[:8] for k, v in arrays.items()},
                    }
                )
                self.java_components.append(component)
                print(f"[+] ✅ Java component: key={component.key.hex()}, iv={component.iv.hex()}")
    
    def _analyze_native_so(self):
        print(f"\n{'─'*70}")
        print(f"  [3/4] Native .so Analysis")
        print(f"{'─'*70}")
        
        lib_dir = self.extract_dir / "lib"
        if not lib_dir.exists():
            print(f"[-] lib/ не найдена")
            return
        
        so_files = []
        for so_file in lib_dir.rglob("*.so"):
            if 'flutter' in so_file.name.lower() or 'VkLayer' in so_file.name:
                continue
            so_files.append(so_file)
        
        print(f"[*] Найдено {len(so_files)} native .so файлов")
        
        for so_file in so_files:
            print(f"[*] Анализ {so_file}")
            component = self._extract_native_crypto(so_file)
            if component:
                self.native_components.append(component)
                print(f"[+] ✅ Native component: key={component.key.hex()}, iv={component.iv.hex()}")
                break  # Берём первый успешный
    
    def _extract_native_crypto(self, so_file: Path) -> Optional[CryptoComponent]:
        with open(so_file, 'rb') as f:
            so_data = f.read()
        
        rodata_offset, rodata_size = find_rodata_section(so_file)
        if not rodata_offset:
            print(f"    [-] .rodata не найдена")
            return None
        
        print(f"    .rodata: offset=0x{rodata_offset:x}, size=0x{rodata_size:x}")
        
        rodata = so_data[rodata_offset:rodata_offset+rodata_size]
        
        # Ищем 4 блока крипто-данных
        blocks = find_crypto_blocks_in_rodata(rodata)
        if not blocks:
            print(f"    [-] Крипто-блоки не найдены")
            print(f"    .rodata hex (первые 128 байт): {rodata[:128].hex()}")
            return None
        
        input_32, key_32, input_16, key_16 = blocks
        
        print(f"    [+] input_32: {input_32[:8].hex()}...")
        print(f"    [+] key_32:   {key_32[:8].hex()}...")
        print(f"    [+] input_16: {input_16.hex()}")
        print(f"    [+] key_16:   {key_16.hex()}")
        
        # Вычисляем с C unsigned семантикой
        partthree_1 = tB(list(input_32), list(key_32), signed=False, rotate=3)
        partthree_2 = tB(list(input_16), list(key_16), signed=False, rotate=3)
        
        print(f"    [+] partthree_1: {partthree_1.hex()}")
        print(f"    [+] partthree_2: {partthree_2.hex()}")
        
        return CryptoComponent(
            name="partthree",
            language=LanguageSemantics.C_UNSIGNED,
            key=partthree_1[:16],
            iv=partthree_2[:8],
            source_file=str(so_file),
            key_length=16,
            iv_length=8,
            metadata={
                "rodata_offset": hex(rodata_offset),
                "input_32": input_32.hex(),
                "key_32": key_32.hex(),
                "input_16": input_16.hex(),
                "key_16": key_16.hex(),
            }
        )
    
    def _find_encrypted_payload(self):
        if self.payload:
            return
        
        print(f"\n{'─'*70}")
        print(f"  [4/4] Encrypted Payload Search")
        print(f"{'─'*70}")
        
        kernel_path = self.extract_dir / "assets" / "flutter_assets" / "kernel_blob.bin"
        if kernel_path.exists():
            with open(kernel_path, 'rb') as f:
                kernel_data = f.read()
            
            pattern = rb'[A-Za-z0-9+/]{40,100}={0,2}'
            for match in re.finditer(pattern, kernel_data):
                b64 = match.group(0).decode()
                try:
                    decoded = base64.b64decode(b64)
                    if len(decoded) in (16, 32, 48, 64, 80):
                        self.payload = EncryptedPayload(
                            ciphertext=decoded,
                            base64=b64,
                            mode="CBC",
                            source=str(kernel_path),
                        )
                        print(f"[+] Найден payload: {b64[:50]}...")
                        return
                except:
                    pass
    
    def _decrypt_flag(self) -> Dict:
        print(f"\n{'='*70}")
        print(f"  Финальная сборка и расшифровка")
        print(f"{'='*70}")
        
        if not self.payload:
            print(f"[-] Payload не найден")
            return {"success": False, "error": "No payload found"}
        
        all_components = (
            self.dart_components + 
            self.java_components + 
            self.native_components
        )
        
        print(f"\n[*] Компоненты:")
        for c in all_components:
            print(f"  - {c.name} ({c.language.value}): key={c.key.hex()}, iv={c.iv.hex()}")
        
        if len(all_components) < 3:
            print(f"\n[-] Найдено только {len(all_components)} компонент (нужно 3)")
            return {"success": False, "error": "Not enough components"}
        
        # Фиксированный порядок: partone (Dart) -> parttwo (Java) -> partthree (Native)
        order = {"partone": 0, "parttwo": 1, "partthree": 2}
        all_components.sort(key=lambda c: order.get(c.name, 99))
        
        combined_key = b''.join(c.key for c in all_components)
        combined_iv = b''.join(c.iv for c in all_components)
        
        print(f"\n[*] Combined key ({len(combined_key)} bytes): {combined_key.hex()}")
        print(f"[*] Combined IV  ({len(combined_iv)} bytes): {combined_iv.hex()}")
        
        from Crypto.Cipher import AES
        
        try:
            cipher = AES.new(combined_key, AES.MODE_CBC, combined_iv)
            decrypted = cipher.decrypt(self.payload.ciphertext)
            
            print(f"\n[*] Raw decrypted: {decrypted.hex()}")
            
            last_byte = decrypted[-1]
            if 0 < last_byte <= 16 and all(b == last_byte for b in decrypted[-last_byte:]):
                decrypted = decrypted[:-last_byte]
                print(f"[*] PKCS7 unpad: {last_byte} bytes removed")
            
            flag = decrypted.decode('utf-8')
            print(f"\n{'🚩'*20}")
            print(f"  ФЛАГ: {flag}")
            print(f"{'🚩'*20}")
            
            return {
                "success": True,
                "flag": flag,
                "key": combined_key.hex(),
                "iv": combined_iv.hex(),
                "components": [c.to_dict() for c in all_components],
                "payload": self.payload.to_dict(),
            }
        
        except Exception as e:
            print(f"[-] Расшифровка не удалась: {e}")
            return {"success": False, "error": str(e)}
    
    def _save_results(self, result: Dict):
        result_path = self.output_dir / "crypto_analysis.json"
        with open(result_path, 'w') as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"\n[*] Результаты сохранены: {result_path}")


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Flutter APK Crypto Extractor')
    parser.add_argument('apk', help='Путь к APK файлу')
    parser.add_argument('-o', '--output', help='Директория для результатов')
    
    args = parser.parse_args()
    
    analyzer = FlutterAPKAnalyzer(args.apk, args.output)
    result = analyzer.analyze()
    
    if result.get('success'):
        print(f"\n✅ Флаг: {result['flag']}")
    else:
        print(f"\n❌ Ошибка: {result.get('error')}")


if __name__ == '__main__':
    main()
