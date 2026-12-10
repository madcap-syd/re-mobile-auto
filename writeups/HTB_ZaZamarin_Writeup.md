# ZaZamarin — HackTheBox Mobile (Hard)

**Flag:** `HTB{wh0_th3_h3ll_st1ll_wr1t3s_1n_x4m4r1n}`
**Category:** Mobile / Reverse Engineering
**Stack:** .NET MAUI (Xamarin) + native C++ (`libflagnative.so`) + custom VM

## TL;DR
Приложение — .NET MAUI. Логика живёт в `AppCTF.dll`, упакованном в assembly-store
`libassemblies.<abi>.blob.so` (XABA, LZ4/XALZ). Цепочка:
`vault.dat + blobWord → Native_SeedAndSettle → M1(C#) → Native_UnsealProgram(AES-GCM)
→ M2(C#) → Native_RunProgram(custom VM) → Native_FinalOpen(AES-GCM) → flag`.
Динамика (Frida/эмулятор) ломается из-за **silent poisoning** анти-отладки.
Побеждает **чистая статическая реимплементация** на Python.

## 1. Recon
- jadx: `classes.dex` пустой по логике → это не Java-приложение.
- `lib/<abi>/`: `libmonosgen-2.0.so`, `libmonodroid.so`, `libassemblies.<abi>.blob.so`,
  `libflagnative.so` → .NET MAUI/Xamarin.
- `assets/vault.dat` (4096 B) — зашифрованный payload.

## 2. Извлечение AppCTF.dll (XABA/XALZ)
Blob — это assembly store: индекс + LZ4-сжатые DLL с магией `XALZ`.
Наш `core/dotnet_analyzer.py` сканирует `XALZ`, читает decompressed-size и
распаковывает все 122 сборки; авторская — одна: `AppCTF.dll`.

## 3. C#-слой (AppCTF.dll)
`ChainRunner` через P/Invoke гоняет данные в native и обратно:
1. `BlobReader.ComputeBlobWord()` — FNV-1a 32-bit по 65536 B @ `0x2000` blob'а.
2. `Native_SeedAndSettle(vault, len, blobWord, outCells)` → 64×uint32.
3. `M1` — 5 двунаправленных раундов → `cellsChurned`.
4. `Native_UnsealProgram` — AES-256-GCM (212 B bytecode).
5. `M2`/`AdvanceKeystreamBlock` — XOR keystream → `mangledProgram`.
6. `Native_RunProgram` — custom VM → 32-B финальный ключ.
7. `Native_FinalOpen` — AES-256-GCM (41 B) → flag.

**Ловушка:** `DecoyFlagGenerator.GetFlag()` (XOR буферов + `Spread`, который является
identity) — это **декой**, а не флаг. Не верифицировать его как результат (zero-FP).

## 4. Native-слой: почему динамика проиграла
- Анти-отладка читает `/proc/self/maps`, `/proc/self/status`, коннектится к портам
  Frida (27042/27043). При детекте **не выходит**, а **молча XOR-портит state**
  (silent poisoning) → все runtime-дампы дают мусор.
- Поэтому `Java.use` (нет JVM), хуки libc, `nc`/`tcpdump` и сканы памяти — бесполезны.
- AES-константы лежат в `.rodata`: unseal nonce@0x8F4/tag@0x900/ct@0x930;
  final nonce@0x910/tag@0x920/ct@0xD30.

## 5. Главная ловушка — ABI blob'а
`blobWord` зависит от **содержимого blob'а, а оно разное per-ABI**:
- arm64-v8a → `0xbdfd7043` (wrong для эталонных констант)
- x86_64   → `0x8bdaee2f` (совпадает с константами AES в x86_64-билде)
Выбор правильного ABI — ключ к сходимости AES-GCM тега.

## 6. Статический солвер (иммунен к анти-отладке)
Полный код — Appendix A (`solve_final.py` / `modules/dotnet_maui_solver.py`).
Контрольные точки:
```
blobWord        = 0x8bdaee2f
cells[0:4]      = 6fb6f36a 25814f5b 0472b921 795c135a
cells_churned   = 116eb38f 6a5472f9 dd997d35 07e4ac08
final_key       = c3ccf72d349394be09d33cdcb34f30da0985862bf2950fedde22962860ee2cef
flag            = HTB{wh0_th3_h3ll_st1ll_wr1t3s_1n_x4m4r1n}
```

## 7. Интеграция в re-mobile-auto (bug-bounty масштабирование)
- `core/dotnet_analyzer.py` — XABA/XALZ экстрактор.
- `core/dotnet_maui_analyzer.py` — детект MAUI + Findings.
- `modules/dotnet_maui_solver.py` — воспроизводимый статический солвер.

Findings (MASVS, zero-FP):
| Finding | MASVS | Severity | Verified | Evidence |
|---|---|---|---|---|
| Hardcoded AES key material in native .rodata | MASVS-CRYPTO-1 | High | YES | nonce/tag/ct @0x8F4/0x900/0x930/0x910/0x920/0xD30 |
| Custom VM obfuscation (15 opcodes) | MASVS-CODE-4 | Info | YES | opcode map @0xEF0, byte_880 |
| Anti-debug silent poisoning | MASVS-RESILIENCE-2 | Info | YES | /proc/self/* + Frida-port probe |
| Extractable managed assemblies (XABA/LZ4) | MASVS-CODE-4 | Medium | YES | 122 DLL из blob |

## 8. Lessons
1. ABI blob'а меняет key material — всегда проверяй, какой ABI даёт сходимость.
2. Silent poisoning делает динамику ненадёжной; статика — источник истины.
3. Декой-генераторы — часть троллинга; не путай с реальным флагом.
4. .NET MAUI = не Java: `Java.use` не работает; работай с IL и native.

## Appendix A: Full static solver
```python
import glob
import struct
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

def rol32(val: int, r: int) -> int:
    val &= 0xFFFFFFFF
    r &= 31
    return ((val << r) | (val >> (32 - r))) & 0xFFFFFFFF

def ror32(val: int, r: int) -> int:
    val &= 0xFFFFFFFF
    r &= 31
    return ((val >> r) | (val << (32 - r))) & 0xFFFFFFFF

# 1. BlobReader.ComputeBlobWord()
def compute_blob_word(blob_so_path: str) -> int:
    with open(blob_so_path, "rb") as f:
        f.seek(8192)
        chunk = f.read(65536)
    h = 2166136261
    for b in chunk:
        h = ((h ^ b) * 16777619) & 0xFFFFFFFF
    return h

# 2. Native_SeedAndSettle (sub_3580 + sub_3650)
def native_seed_and_settle(vault: bytes, blob_word: int) -> list[int]:
    a2 = len(vault)
    v4 = (blob_word ^ 0x811C9DC5) & 0xFFFFFFFF
    state = [0] * 64
    for i in range(64):
        v6 = v4
        if a2 > 0:
            v7 = 0
            limit = a2 & ~1
            while v7 != limit:
                v8 = (16777619 * (v6 ^ ((i + vault[v7]) & 0xFFFFFFFF))) & 0xFFFFFFFF
                tmp = (16777619 * (v8 ^ ((i + vault[v7 + 1]) & 0xFFFFFFFF) ^ (v8 >> 11))) & 0xFFFFFFFF
                v6 = (tmp ^ (tmp >> 11)) & 0xFFFFFFFF
                v7 += 2
            if a2 & 1:
                v9 = (16777619 * (v6 ^ ((i + vault[v7]) & 0xFFFFFFFF))) & 0xFFFFFFFF
                v6 = (v9 ^ (v9 >> 11)) & 0xFFFFFFFF
        state[i] = v6

    bufs = [state[:], [0] * 64]
    v3 = 0
    for i in range(4096):
        cur = bufs[i & 1]
        nxt = bufs[(i + 1) & 1]
        for j in range(64):
            v8 = cur[j]
            v9 = (
                v8
                ^ rol32(cur[(j - 1) & 0x3F], ((7 * i) & 0xF) + 1)
                ^ ror32(cur[(j + 1) & 0x3F], ((11 * i) & 0xF) + 1)
            ) & 0xFFFFFFFF
            inner = (j + v3 - 2048144777 * v9) & 0xFFFFFFFF
            v10 = (
                (-1028477379 * (inner ^ (inner >> 15)))
                ^ rol32(v8, ((i >> 3) & 0xF) + 1)
            ) & 0xFFFFFFFF
            nxt[j] = (v10 ^ (v10 >> 16)) & 0xFFFFFFFF
        v3 = (v3 - 1640531527) & 0xFFFFFFFF
    return bufs[0]

# 3. ChainRunner.M1
def m1(cells: list[int]) -> list[int]:
    arr = cells[:]
    for i in range(5):
        forward = (i % 2 == 0)
        for j in range(64):
            num = j if forward else (63 - j)
            x = arr[(num - 1) & 63]
            num2 = arr[num]
            x2 = arr[(num + 1) & 63]
            num3 = (num2 + rol32(x, 7) + ror32(x2, 17)) & 0xFFFFFFFF
            num3 = (num3 * 2246822507) & 0xFFFFFFFF
            arr[num] = rol32(num3, 13)
    return arr

# 4. Native_UnsealProgram
def native_unseal_program(cells_churned: list[int]) -> bytes:
    raw_256 = struct.pack("<64I", *cells_churned)
    key = bytearray(32)
    for i in range(0, 32, 4):
        key[i:i+4] = raw_256[i:i+4][::-1]

    nonce_8f4 = bytes.fromhex("7adceec946572e6b0768b764")
    tag_900   = bytes.fromhex("ff418a2cfbe11b454971f95627c3b152")
    ct_930    = bytes.fromhex(
        "1bce37665051f99ad2add917f862d1a3c96884c9b22b975cfeb971332db734f1"
        "025c6015a5caf9de39c430b8ff0f785523e20fbd6d34d933fb7316ff290f4003"
        "02bf9f8e14a96cf04477b89d3b8fd49a2f53f5cb0be8fc377a94db9bf4971723"
        "4be82361734731234b5fe734427923442bc4003eba36f4c3aeab29bc17dd73c6"
        "adc61ed42cf1dc09259f8a94a4e9cd01bd6e3fa54e33069fd85b90223d2d6676"
        "2f9ac5da24207df7dba58eb79b066d367b4e29a25fac980c5838115dd7238359"
        "b530f633af75747e0c99640b95db02545a6a0377"
    )
    return AESGCM(bytes(key)).decrypt(nonce_8f4, ct_930 + tag_900, None)

# 5. ChainRunner.M2 & AdvanceKeystreamBlock
def m2(program: bytes, cells_churned: list[int]) -> bytes:
    state = cells_churned[:]
    out = bytearray(len(program))
    i = 0
    block_idx = 0
    while i < len(program):
        state[0] = (state[0] + block_idx) & 0xFFFFFFFF
        for idx in range(64):
            x = state[(idx - 1) & 63]
            num = (state[idx] + rol32(x, 11)) & 0xFFFFFFFF
            num = (num * 3266489917) & 0xFFFFFFFF
            state[idx] = rol32(num, 9)
        for idx in range(63, -1, -1):
            x2 = state[(idx + 1) & 63]
            num2 = (state[idx] + rol32(x2, 13)) & 0xFFFFFFFF
            num2 = (num2 * 3266489917) & 0xFFFFFFFF
            state[idx] = rol32(num2, 7)
        ks = struct.pack(">64I", *state)
        chunk_len = min(256, len(program) - i)
        for j in range(chunk_len):
            out[i + j] = program[i + j] ^ ks[j]
        i += chunk_len
        block_idx += 1
    return bytes(out)

# 6. Tái tạo bảng Opcode từ vùng nhớ 0xEF0..0xF5F và chạy VM sub_4110
def build_opcode_map() -> dict[int, int]:
    byte_880 = bytes.fromhex("01 0a 0c 03 06 08 0f 07 00 0b 04 0d 02 09 05 0e")
    mem_ef0 = bytes.fromhex(
        "45 36 00 00 02 37 00 00 0d 6b 07 1d 0c d3 03 39 00 a1 09 0e 0e 2a 08 94"
        "0a 77 06 e6 04 8b 0e 2a 0b c3 02 d0 05 52 01 4c e0 ff ff ff e8 ff ff ff"
        "f8 ff ff ff 01 1b 03 3b b8 00 00 00 16 00 00 00 0c 05 00 00 d4 00 00 00"
        "1c 05 00 00 e8 00 00 00 2c 05 00 00 fc 00 00 00 3c 05 00 00 10 01 00 00"
        "4c 05 00 00 24 01 00 00 6c 05 00 00 3c 01 00 00"
    )
    base_va = 0xEF0
    v11 = 30651
    op_map = {}
    for v10 in range(16):
        v12 = byte_880[v10]
        va_ptr = 0xF08
        if (v11 >> v10) & 1:
            disp_off = (0xF18 - base_va) + (v12 & 0xFFFFFFFC)
            disp = struct.unpack_from("<i", mem_ef0, disp_off)[0]
            va_ptr = 0xF18 + disp
        entry_off = (va_ptr - base_va) + 2 * (v12 & 3)
        op_val, b0_val = struct.unpack_from("<BB", mem_ef0, entry_off)
        op_map[b0_val] = op_val
    return op_map

def run_vm(vm_code: bytes, cells_churned: list[int], op_map: dict[int, int]) -> bytes:
    ram = cells_churned[:]
    regs = [0] * 8
    pc = 0
    num_insns = len(vm_code) // 4
    cycles = 16000000
    while cycles > 0 and pc < num_insns:
        cycles -= 1
        b0, b1, b2, b3 = vm_code[4*pc : 4*pc + 4]
        op = op_map[b0]
        dst, src1, src2 = b1 & 7, b2 & 7, b3 & 7
        pc += 1
        if op == 0:   ram[regs[src1] & 0x3F] = regs[src2]
        elif op == 1: regs[dst] = ram[regs[src1] & 0x3F]
        elif op == 2: regs[dst] = (regs[dst] - 1) & 0xFFFFFFFF
        elif op == 3: regs[dst] = (regs[src1] ^ regs[src2]) & 0xFFFFFFFF
        elif op == 4: regs[dst] = (regs[src1] & regs[src2]) & 0xFFFFFFFF
        elif op == 5: regs[dst] = (regs[src1] | regs[src2]) & 0xFFFFFFFF
        elif op == 6: regs[dst] = rol32(regs[src1], regs[src2] & 0x1F)
        elif op == 7: regs[dst] = ror32(regs[src1], regs[src2] & 0x1F)
        elif op == 8: regs[dst] = (regs[src1] >> (regs[src2] & 0xFF)) & 0xFFFFFFFF
        elif op == 9: regs[dst] = (regs[src1] + regs[src2]) & 0xFFFFFFFF
        elif op == 10: regs[dst] = (regs[src1] - regs[src2]) & 0xFFFFFFFF
        elif op == 11: regs[dst] = (regs[src1] * regs[src2]) & 0xFFFFFFFF
        elif op == 12: regs[dst] = (b2 << 8) | b3
        elif op == 13:
            if regs[dst] != 0: pc = (b2 << 8) | b3
        elif op == 14:
            return struct.pack(">8I", *regs)
    return b""

# 7. Native_FinalOpen
def native_final_open(final_key: bytes) -> bytes:
    nonce_910 = bytes.fromhex("06902d5bf7f6789513b85658")
    tag_920   = bytes.fromhex("6b01c784b587b7aded1f22a855c8d7de")
    ct_d30    = bytes.fromhex("bc393fb01fc9cc1ce9443b05df560c61b4364d3000f4e8579755f7e611863821cc348f677672a8540b")
    return AESGCM(final_key).decrypt(nonce_910, ct_d30 + tag_920, None)

if __name__ == "__main__":
    vault = open("assets/vault.dat", "rb").read()
    blob_word = compute_blob_word("apk_unzip_x64/lib/x86_64/libassemblies.x86_64.blob.so")
    print(f"[*] blobWord: {hex(blob_word)}")

    cells = native_seed_and_settle(vault, blob_word)
    print(f"[*] cells[0:4]: {[hex(x) for x in cells[:4]]}")
    
    cells_churned = m1(cells)
    print(f"[*] cells_churned[0:4]: {[hex(x) for x in cells_churned[:4]]}")
    
    unsealed_prog = native_unseal_program(cells_churned)
    print(f"[*] unsealed_prog length: {len(unsealed_prog)}")
    
    mangled_prog = m2(unsealed_prog, cells_churned)
    print(f"[*] mangled_prog length: {len(mangled_prog)}")

    v74 = cells_churned[:]
    for idx in range(64):
        v74[idx] = rol32((-1028477379 * (v74[idx] + rol32(v74[(idx - 1) & 0x3F], 11))) & 0xFFFFFFFF, 9)
    for idx in range(63, -1, -1):
        v74[idx] = rol32((-1028477379 * (v74[idx] + rol32(v74[(idx + 1) & 0x3F], 13))) & 0xFFFFFFFF, 7)

    v74_bytes = struct.pack("<64I", *v74)
    xor_stream = bytearray()
    for v32 in range(16):
        blk = v74_bytes[v32 * 16 : (v32 + 1) * 16]
        xor_stream.extend(b"".join(blk[k:k+4][::-1] for k in range(0, 16, 4)))

    vm_code = bytes(a ^ b for a, b in zip(mangled_prog, xor_stream[:212]))
    print(f"[*] vm_code length: {len(vm_code)}")
    
    final_key = run_vm(vm_code, cells_churned, build_opcode_map())
    print(f"[*] final_key: {final_key.hex()}")
    
    flag = native_final_open(final_key)
    print(f"\n🚩🚩🚩 ФЛАГ: {flag.decode()} 🚩🚩🚩\n")
```
