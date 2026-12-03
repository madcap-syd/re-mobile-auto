# HTB APKey — Obfuscated Android APK Reverse Engineering

**Категория:** Reverse Engineering  
**Платформа:** Android (Obfuscated Java)  
**Флаг:** `HTB{m0r3_0bfusc4t1on_w0uld_n0t_hurt}`

## Описание

APKey — Android APK с обфусцированным кодом. При правильном логине (admin / MD5 пароля) показывает зашифрованный ключ. Нужно найти ключ без запуска приложения.

## Анализ

### MainActivity

```java
if (username.equals("admin")) {
    if (md5(password).equals("a2a3d412e92d896134d9c9126d756f")) {
        Toast.makeText(context, b.a(g.a()), 1).show();
    }
}
```

`b.a(g.a())` — метод `g.a()` возвращает зашифрованную строку, `b.a()` её расшифровывает.

### Паттерн обфускации: ArrayList-based string hiding

8 классов (`a`, `c`, `d`, `e`, `f`, `h`, `i`, `g`) возвращают строки через `ArrayList.add()` + `get(N)`:

```java
public class a {
    public static String a() {
        ArrayList arrayList = new ArrayList();
        arrayList.add("LmBf5G6h9j");
        // ... ещё 9 строк
        return (String) arrayList.get(3);  // "85S94kFpV1"
    }
}
```

## Решение

### Шаг 1: Строки из источников

| Класс | Индекс get() | Возвращает |
|-------|--------------|------------|
| `a.a()` | 3 | `"85S94kFpV1"` |
| `c.a()` | 4 | `"FlEGyL"` |
| `d.a()` | 0 | `"wAxcoc"` |
| `e.a()` | 7 | `"HyeaX9"` |
| `f.a()` | 1 | `"6HxWkw"` |
| `h.a()` | 6 | `"kHtZuV"` |
| `i.a()` | 4 | `"rSE6qY"` |

### Шаг 2: Реконструкция зашифрованной строки (g.a())

Метод собирает строку через `sb.append()`, чередуя литералы из локальных ArrayList и вызовы источников:

```
1UlBm2kHtZuVrSE6qY6HxWkwHyeaX92DabnRFlEGyLWod2bkwAxcoc85S94kFpV1
```

### Шаг 3: Реконструкция ключа (b.a())

Ключ собирается из `charAt()` вызовов. Важная деталь — `toLowerCase()` применяется не ко всем символам, и в jadx-выводе присваивания переменных отделены от их использования, поэтому парсинг двухэтапный:

```python
key = "kV9qhuzZkvvrgW6F"  # 16 байт = AES-128
```

### Шаг 4: Алгоритм (g.b())

```python
algorithm = "AES"  # по умолчанию ECB
```

### Шаг 5: Дешифровка

```python
import base64
from Crypto.Cipher import AES

encrypted = base64.b64decode(
    "1UlBm2kHtZuVrSE6qY6HxWkwHyeaX92DabnRFlEGyLWod2bkwAxcoc85S94kFpV1"
)
cipher = AES.new(b"kV9qhuzZkvvrgW6F", AES.MODE_ECB)
decrypted = cipher.decrypt(encrypted)

# PKCS7 unpad
pad = decrypted[-1]
flag = decrypted[:-pad].decode('utf-8')
print(flag)
```

**Флаг:** `HTB{m0r3_0bfusc4t1on_w0uld_n0t_hurt}`

## Автоматизация

Модуль `modules/obfuscated_crypto_extractor.py` в фреймворке `re-mobile-auto` решает такие задачи автоматически:

1. `core/apk_classifier.py` классифицирует APK как `obfuscated` (паттерны ArrayList + SecretKeySpec)
2. Находит крипто-класс (`SecretKeySpec` + `Cipher` + `Base64.decode`)
3. Находит генератор в том же пакете (`StringBuilder` + `ArrayList`)
4. Извлекает все источники строк (учитывая `Base64.padSymbol` = 61)
5. Реконструирует зашифрованную строку из `sb.append()` с поддержкой нескольких ArrayList
6. Реконструирует ключ двухэтапным парсингом (присваивания → использования с `toLowerCase()`)
7. Дешифрует AES ECB/CBC с PKCS7 unpadding

```bash
python3 main.py APKey.apk -o reports
```

```
[*] Obfuscated APK detected!
[1/4] Crypto Class: Found (c.b.a.b)
[2/4] Generator Class: Found (c.b.a.g)
[3/4] String Sources Found: 7
[4/4] Reconstruction
  Key: kV9qhuzZkvvrgW6F
  Algorithm: AES

ФЛАГ: HTB{m0r3_0bfusc4t1on_w0uld_n0t_hurt}
```

## Выводы

- **ArrayList-based obfuscation** — популярный метод сокрытия строк в Android malware
- **Двухэтапный парсинг ключа** обязателен: jadx разносит объявления переменных и их использование
- **`toLowerCase()` ловушка** — часть символов конвертируется, часть нет; игнорирование даёт неверный ключ
- **Константы jadx** (`Base64.padSymbol`) ломают наивный парсер byte-массивов — нужен fallback
- Задача полностью автоматизирована в фреймворке

## Ссылки

- [jadx](https://github.com/skylot/jadx)
- [re-mobile-auto](https://github.com/madcap-syd/re-mobile-auto)
