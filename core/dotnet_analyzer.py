"""
Core: .NET MAUI / Xamarin assembly extractor.
Parses XABA assembly store in libassemblies.<arch>.blob.so (ELF payload section),
extracts managed DLLs, decompresses XALZ (LZ4 block).
Format refs: dotnet/android AssemblyStores.md, pymauistore, maui-packer.
"""
from __future__ import annotations
import struct
from pathlib import Path
from typing import List, Optional

XABA_MAGIC = 0x41424158
XALZ_MAGIC = b'XALZ'


def _payload_offset(blob: Path) -> int:
    try:
        from elftools.elf.elffile import ELFFile
        with open(blob, 'rb') as f:
            elf = ELFFile(f)
            sec = elf.get_section_by_name('payload')
            if sec is not None:
                return sec['sh_offset']
    except Exception:
        pass
    data = blob.read_bytes()
    off = data.find(b'XABA')
    return off if off >= 0 else 0


def _decompress(data: bytes) -> bytes:
    if data[:4] == XALZ_MAGIC:
        import lz4.block
        usize = struct.unpack_from('<I', data, 8)[0]
        return lz4.block.decompress(data[12:], uncompressed_size=usize)
    return data


def extract_assemblies(blob_path: str, out_dir: str) -> List[str]:
    blob = Path(blob_path)
    data = blob.read_bytes()
    ps = _payload_offset(blob)
    magic, version, entry_count, index_entry_count, index_size = struct.unpack_from('<5I', data, ps)
    if magic != XABA_MAGIC:
        raise ValueError(f'Not XABA: {magic:#x}')
    print(f'[dotnet] XABA v{version}: {entry_count} assemblies, index_size={index_size}, payload@{ps:#x}')
    pos = ps + 20 + index_size
    descs = []
    for _ in range(entry_count):
        descs.append(struct.unpack_from('<7I', data, pos)); pos += 28
    names = []
    for _ in range(entry_count):
        nlen = struct.unpack_from('<I', data, pos)[0]; pos += 4
        names.append(data[pos:pos+nlen].decode('utf-8', 'ignore')); pos += nlen
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    extracted = []
    for (mapping, doff, dsize, *_rest), name in zip(descs, names):
        start = ps + doff
        chunk = data[start:start+4]
        if chunk[:2] != b'MZ' and chunk != XALZ_MAGIC:
            start = doff
        raw = data[start:start+dsize]
        dll = _decompress(raw)
        if not name.lower().endswith('.dll'):
            name += '.dll'
        fp = out / name
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_bytes(dll)
        extracted.append(str(fp))
    print(f'[dotnet] extracted {len(extracted)} assemblies -> {out_dir}')
    return extracted


if __name__ == '__main__':
    import sys
    extract_assemblies(sys.argv[1], sys.argv[2])
