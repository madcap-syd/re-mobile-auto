# 📱 re-mobile-auto

**Автоматизированный фреймворк для реверс-инжиниринга Android APK**

## 🚀 Возможности

- 📦 **Умная распаковка**: apktool + jadx
- 🔍 **Статический анализ**: Поиск crypto, root detection, secrets
- 🧠 **Ghidra Headless**: Авто-анализ нативных .so библиотек  
- 🕷 **Frida генерация**: Авто-создание frida_bypass.js и frida_native_bypass.js
- 🐳 **Docker**: 100% воспроизводимость окружения

## 🛠 Быстрый старт

### Docker (рекомендуется)
\`\`\`bash
docker build -t re-mobile-auto:latest .
docker run --rm -v $(pwd)/reports:/app/reports re-mobile-auto:latest target.apk
\`\`\`

### Локально
\`\`\`bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python3 main.py target.apk
\`\`\`

## 📂 Результаты

После анализа в `reports/<target>/`:
- `initial_intel.json` - полный JSON с уязвимостями
- `frida_bypass.js` - хуки для Java
- `frida_native_bypass.js` - хуки для Native
- `jadx_sources/` - декомпилированный Java код

## 🏢 Применение

    * Аудит безопасности Android приложений
    * Анализ вредоносного ПО  
    ️* Валидация RASP-защит
    * Обход SSL Pinning

---

## 🦋 Flutter APK Analysis

Автоматический анализ Flutter APK с извлечением крипто-компонентов.

### Возможности

- **Dart Kernel Analysis**: Извлечение hardcoded ключей/IV из `kernel_blob.bin`
- **Java/Kotlin Dex Analysis**: Декомпиляция `.dex` через jadx, извлечение signed byte массивов
- **Native SO Analysis**: Парсинг `.so` файлов, извлечение unsigned данных из `.rodata`
- **Автоматическая семантика**: Правильная обработка signed/unsigned для каждого языка
- **Flag Decryption**: Сборка ключа/IV и расшифровка флага

### Использование

\`\`\`bash
python3 modules/flutter_crypto_extractor.py <apk_path> [-o output_dir]
\`\`\`

### Пример

\`\`\`bash
python3 modules/flutter_crypto_extractor.py \
  workspaces/jigsaw/mobile_jigsaw/Jigsaw.apk \
  -o workspaces/jigsaw/analysis
\`\`\`

### Writeup: HTB Jigsaw

Полный разбор задачи HTB Jigsaw с объяснением signed/unsigned семантики:  
📖 [HTB Jigsaw Writeup](writeups/HTB_Jigsaw_Writeup.md)

### Ключевые концепции

| Язык | Тип | Диапазон | Операции |
|------|-----|----------|----------|
| Dart | `int` | 0-255 | Unsigned bitwise |
| Java | `byte` | -128-127 | Signed bitwise |
| C | `uint8_t` | 0-255 | Unsigned bitwise |
