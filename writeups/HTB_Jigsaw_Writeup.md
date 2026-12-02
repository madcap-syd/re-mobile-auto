# HTB Jigsaw — Flutter APK Reverse Engineering Writeup

**Категория:** Reverse Engineering  
**Платформа:** Android (Flutter)  
**Флаг:** `HTB{It's_great_to_puzzle_the_pieces}`

## 📋 Описание задачи

Jigsaw — это Flutter APK приложение с формой логина. При вводе неправильных учётных данных показывается сообщение "Crack me and find the flag". Наша задача — найти и расшифровать флаг.

## 🔍 Первоначальный анализ

### Структура APK

\`\`\`bash
unzip -l Jigsaw.apk | grep -E "\.(so|bin|dex)$"
\`\`\`

Ключевые файлы:
- `assets/flutter_assets/kernel_blob.bin` (41MB) — Dart kernel (debug-сборка)
- `assets/flutter_assets/isolate_snapshot_data` — Dart snapshot
- `lib/arm64-v8a/libmenascyber.so` — Native библиотека
- `lib/x86_64/libmenascyber.so` — Native библиотека для x86_64
- `classes.dex` — Java/Kotlin код

### Определение типа сборки

Flutter приложения бывают двух типов:
1. **Release сборка**: Dart код компилируется в AOT → `libapp.so`
2. **Debug сборка**: Dart код остаётся в `kernel_blob.bin` (Dart kernel format)

В нашем случае — **debug сборка**, так как есть `kernel_blob.bin` и нет `libapp.so`.

## 🎯 Ключевое наблюдение

При декомпиляции через jadx находим `piecesOf.java` с методами `rR()` и `tB()`:

\`\`\`java
private final byte rR(byte v, int c) {
    return (byte) ((v >> c) | (v << (8 - c)));
}

private final byte[] tB(byte[] i, byte[] p) {
    int length = i.length;
    byte[] bArr = new byte[length];
    for (int i2 = 0; i2 < length; i2++) {
        bArr[i2] = INSTANCE.rR((byte) (i[i2] ^ p[i2 % p.length]), 3);
    }
    return bArr;
}
\`\`\`

А в `kernel_blob.bin` находим Dart код:

\`\`\`dart
final List<int> _hardcodedKey = List<int>.generate(32, (i) => (i + 1) % 256);
final List<int> _hardcodedIV = List<int>.generate(16, (i) => (i + 10) % 256);

List<int> _deterministicShuffle(List<int> input, int shift) {
    return List<int>.generate(input.length, (i) {
        return input[(i + shift) % input.length];
    });
}

Future<Map<String, List<int>>> partone() async {
    final shuffledKey = _deterministicShuffle(_hardcodedKey, 5);
    final shuffledIV = _deterministicShuffle(_hardcodedIV, 3);
    return {"key": shuffledKey, "iv": shuffledIV};
}
\`\`\`

И зашифрованный флаг:
\`\`\`dart
final String _encryptedFlagBase64 = 'aZ/KF0GsnN81j5XStQyKz3vXtktTVN5zFqy5lwTmub6fx5w70c+p08O0OWcn/9nh';
\`\`\`

## 💡 Ключевой инсайт: Signed vs Unsigned семантика

**Это главная сложность задачи!**

| Язык | Тип данных | Диапазон | Побитовые операции |
|------|-----------|----------|-------------------|
| **Dart** | `int` | 0-255 | **Unsigned** |
| **Java** | `byte` | -128 до 127 | **Signed** (arithmetic shift) |
| **C** | `uint8_t` | 0-255 | **Unsigned** |

### Почему это важно?

Функция `rR(v, c)` делает rotate right:
\`\`\`
result = (v >> c) | (v << (8 - c))
\`\`\`

**В Java** оператор `>>` — это **arithmetic shift** (со знаком):
- Для положительных чисел: старшие биты заполняются нулями
- Для отрицательных чисел: старшие биты заполняются **единицами**

**Пример:**
\`\`\`python
# Java (signed)
v = 235  # unsigned
v_signed = 235 - 256 = -21  # signed byte
result = (-21 >> 3) | (-21 << 5)
# -21 >> 3 = -3 (арифметический сдвиг, старшие биты = 1)
# -21 << 5 = -672
# result = -3 | -672 = -675 & 0xFF = 243

# C/Dart (unsigned)
v = 235
result = (235 >> 3) | (235 << 5)
# 235 >> 3 = 29
# 235 << 5 = 7520 & 0xFF = 160
# result = 29 | 160 = 189
\`\`\`

**Разные результаты!** Это критично для правильного вычисления ключа.

## 🔧 Решение

### Часть 1: Dart (partone)

\`\`\`python
hardcoded_key = [(i + 1) % 256 for i in range(32)]
hardcoded_iv = [(i + 10) % 256 for i in range(16)]

def det_shuffle(inp, shift):
    return [inp[(i + shift) % len(inp)] for i in range(len(inp))]

shuffled_key = det_shuffle(hardcoded_key, 5)
shuffled_iv = det_shuffle(hardcoded_iv, 3)

partone_key = shuffled_key[:8]
partone_iv = shuffled_iv[:4]
\`\`\`

Результат:
- `partone_key`: `060708090a0b0c0d`
- `partone_iv`: `0d0e0f10`

### Часть 2: Java (parttwo) — SIGNED семантика

\`\`\`python
def rR_signed(v, c):
    if v >= 128:
        v_signed = v - 256
    else:
        v_signed = v
    result = (v_signed >> c) | (v_signed << (8 - c))
    return result & 0xFF

def tB_signed(i, p):
    result = []
    for j in range(len(i)):
        xored = i[j] ^ p[j % len(p)]
        xored_signed = xored if xored < 128 else xored - 256
        rotated = rR_signed(xored_signed, 3)
        result.append(rotated)
    return bytes(result)

xP1 = [90, 107, 124, 141, 158, 175, 176, 193, 210, 227, 244, 5, 22, 39, 56, 73]
oB1 = [96, 61, 235, 16, 21, 202, 113, 190, 43, 115, 174, 240, 133, 125, 119, 129,
       31, 53, 44, 7, 59, 97, 8, 215, 45, 152, 16, 163, 9, 20, 223, 244]

parttwo_1 = tB_signed(oB1, xP1)
parttwo_key = parttwo_1[:8]
\`\`\`

Результат:
- `parttwo_key`: `47caf2f3f1acf8ef`
- `parttwo_iv`: `f745c7c9`

### Часть 3: Native C (partthree) — UNSIGNED семантика

\`\`\`python
def rR_unsigned(v, c):
    v &= 0xFF
    return ((v >> c) | (v << (8 - c))) & 0xFF

def tB_unsigned(i, p):
    return bytes(rR_unsigned(i[j] ^ p[j % len(p)], 3) for j in range(len(i)))

input_32 = bytes.fromhex("020102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f")
key_32 = bytes.fromhex("5a6b7c8d9eafb0c1d2e3f405162738495a6b7c8d9eafb0c1")

partthree_1 = tB_unsigned(input_32, key_32)
partthree_key = partthree_1[:16]
\`\`\`

Результат:
- `partthree_key`: `0b4dcfd15355d6d85b5ddfc14345c6c8`
- `partthree_iv`: `5751d3dd5f59dac4`

### Сборка ключа и расшифровка

\`\`\`python
from Crypto.Cipher import AES
import base64

combined_key = bytes([
    0x06, 0x07, 0x08, 0x09, 0x0a, 0x0b, 0x0c, 0x0d,
    0x47, 0xca, 0xf2, 0xf3, 0xf1, 0xac, 0xf8, 0xef,
    0x0b, 0x4d, 0xcf, 0xd1, 0x53, 0x55, 0xd6, 0xd8,
    0x5b, 0x5d, 0xdf, 0xc1, 0x43, 0x45, 0xc6, 0xc8
])

combined_iv = bytes([
    0x0d, 0x0e, 0x0f, 0x10,
    0xf7, 0x45, 0xc7, 0xc9,
    0x57, 0x51, 0xd3, 0xdd,
    0x5f, 0x59, 0xda, 0xc4
])

ct = base64.b64decode("aZ/KF0GsnN81j5XStQyKz3vXtktTVN5zFqy5lwTmub6fx5w70c+p08O0OWcn/9nh")

cipher = AES.new(combined_key, AES.MODE_CBC, combined_iv)
decrypted = cipher.decrypt(ct)

last_byte = decrypted[-1]
if 0 < last_byte <= 16 and all(b == last_byte for b in decrypted[-last_byte:]):
    decrypted = decrypted[:-last_byte]

flag = decrypted.decode('utf-8')
print(f"Флаг: {flag}")
\`\`\`

**Результат:**
\`\`\`
Флаг: HTB{It's_great_to_puzzle_the_pieces}
\`\`\`

## 🛠 Автоматизация

Модуль `flutter_crypto_extractor.py` для фреймворка `re-mobile-auto` автоматически:

1. **Извлекает Dart код** из `kernel_blob.bin` (unsigned семантика)
2. **Декомпилирует Java** через jadx и находит крипто-классы (signed семантика)
3. **Анализирует native .so** через readelf (unsigned семантика)
4. **Собирает ключ/IV** и расшифровывает флаг

### Использование

\`\`\`bash
python3 modules/flutter_crypto_extractor.py target.apk -o analysis/
\`\`\`

### Вывод модуля

\`\`\`
[1/4] Dart Kernel Analysis
[+] _hardcodedKey: length=32, offset=1
[+] _hardcodedIV:  length=16, offset=10
[+] ✅ Dart component: key=060708090a0b0c0d, iv=0d0e0f10

[2/4] Java/Kotlin Dex Analysis
[+] Crypto class: piecesOf.java
[+] ✅ Java component: key=47caf2f3f1acf8ef, iv=f745c7c9

[3/4] Native .so Analysis
[+] ✅ Native component: key=0b4dcfd15355d6d85b5ddfc14345c6c8, iv=5751d3dd5f59dac4

[Финальная сборка]
[*] Combined key (32 bytes): 060708090a0b0c0d47caf2f3f1acf8ef0b4dcfd15355d6d85b5ddfc14345c6c8
[*] Combined IV  (16 bytes): 0d0e0f10f745c7c95751d3dd5f59dac4

🚩🚩🚩 ФЛАГ: HTB{It's_great_to_puzzle_the_pieces} 🚩🚩🚩
\`\`\`

## 📚 Выводы

1. **Flutter debug-сборки** хранят Dart код в `kernel_blob.bin`, а не в `libapp.so`
2. **Signed/unsigned семантика** критична при реверс-инжиниринге мультиязычных приложений
3. **Java `byte`** — signed (-128 до 127), использует arithmetic shift (`>>`)
4. **C `uint8_t`** и **Dart `int`** — unsigned (0 до 255), используют logical shift
5. **Автоматизация** возможна через парсинг kernel_blob.bin, jadx output и readelf

## 🔗 Ресурсы

- [Flutter Reverse Engineering](https://medium.com/@amit.nirmal/reverse-engineering-flutter-apps-part-1-2580c2e885a8)
- [Dart Kernel Format](https://github.com/dart-lang/sdk/blob/main/runtime/docs/kernel.md)
- [Java Signed Bytes](https://docs.oracle.com/javase/specs/jls/se8/html/jls-4.html#jls-4.2.1)
- [re-mobile-auto framework](https://github.com/madcap-syd/re-mobile-auto)
