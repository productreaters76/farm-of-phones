#!/usr/bin/env python3
"""Deterministic pure-Python Dalvik DEX builder for `PfClip` UTF-8 clipboard helper.

Generates a ~1.2 KB spec-compliant `pf_clip.dex` (`dex\\n035\\0`) embedded into `phonefarm-agent`
so physical Android devices can paste arbitrary UTF-8 / Cyrillic / special password strings via
Android's stock `IClipboard` + `KEYCODE_PASTE` (279) without installing any third-party IME APK.
"""

from __future__ import annotations

import hashlib
import struct
import zlib
from pathlib import Path


def _uleb128(val: int) -> bytes:
    out = bytearray()
    while True:
        byte = val & 0x7F
        val >>= 7
        if val != 0:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _mutf8_string_data(s: str) -> bytes:
    utf16_len = len(s.encode("utf-16-le")) // 2
    raw = s.encode("utf-8") + b"\x00"
    return _uleb128(utf16_len) + raw


def _align4(buf: bytearray) -> None:
    while len(buf) % 4 != 0:
        buf.append(0)


def build_pf_clip_dex() -> bytes:
    strings = sorted(
        {
            "<init>",
            "I",
            "LPfClip;",
            "Landroid/content/ClipData;",
            "Landroid/content/IClipboard$Stub;",
            "Landroid/content/IClipboard;",
            "Landroid/os/IBinder;",
            "Landroid/os/ServiceManager;",
            "Landroid/util/Base64;",
            "Ljava/lang/CharSequence;",
            "Ljava/lang/Object;",
            "Ljava/lang/String;",
            "LL",
            "LLI",
            "LLL",
            "UTF-8",
            "V",
            "VL",
            "VLL",
            "VLLLII",
            "[B",
            "[Ljava/lang/String;",
            "asInterface",
            "clipboard",
            "com.android.shell",
            "decode",
            "getService",
            "main",
            "newPlainText",
            "setPrimaryClip",
            "text",
        }
    )
    str_idx = {s: i for i, s in enumerate(strings)}

    type_descriptors = sorted(
        [
            "I",
            "LPfClip;",
            "Landroid/content/ClipData;",
            "Landroid/content/IClipboard$Stub;",
            "Landroid/content/IClipboard;",
            "Landroid/os/IBinder;",
            "Landroid/os/ServiceManager;",
            "Landroid/util/Base64;",
            "Ljava/lang/CharSequence;",
            "Ljava/lang/Object;",
            "Ljava/lang/String;",
            "V",
            "[B",
            "[Ljava/lang/String;",
        ],
        key=lambda t: str_idx[t],
    )
    type_idx = {t: i for i, t in enumerate(type_descriptors)}

    # Protos: (shorty, return_type, (param_types...))
    raw_protos = [
        ("LLI", "[B", ("Ljava/lang/String;", "I")),  # Base64.decode(String, int) -> byte[]
        ("VLL", "V", ("[B", "Ljava/lang/String;")),  # String.<init>(byte[], String) -> void
        (
            "LLL",
            "Landroid/content/ClipData;",
            ("Ljava/lang/CharSequence;", "Ljava/lang/CharSequence;"),
        ),  # ClipData.newPlainText
        ("LL", "Landroid/os/IBinder;", ("Ljava/lang/String;",)),  # ServiceManager.getService
        (
            "LL",
            "Landroid/content/IClipboard;",
            ("Landroid/os/IBinder;",),
        ),  # IClipboard$Stub.asInterface
        (
            "VLLLII",
            "V",
            (
                "Landroid/content/ClipData;",
                "Ljava/lang/String;",
                "Ljava/lang/String;",
                "I",
                "I",
            ),
        ),  # IClipboard.setPrimaryClip
        ("VL", "V", ("[Ljava/lang/String;",)),  # PfClip.main(String[])
    ]
    raw_protos.sort(
        key=lambda p: (type_idx[p[1]], tuple(type_idx[t] for t in p[2]))
    )
    proto_idx = {(p[1], p[2]): i for i, p in enumerate(raw_protos)}

    # Methods: (class_type, (ret_type, params_tuple), method_name)
    raw_methods = [
        ("LPfClip;", ("V", ("[Ljava/lang/String;",)), "main"),
        (
            "Landroid/content/ClipData;",
            (
                "Landroid/content/ClipData;",
                ("Ljava/lang/CharSequence;", "Ljava/lang/CharSequence;"),
            ),
            "newPlainText",
        ),
        (
            "Landroid/content/IClipboard$Stub;",
            ("Landroid/content/IClipboard;", ("Landroid/os/IBinder;",)),
            "asInterface",
        ),
        (
            "Landroid/content/IClipboard;",
            (
                "V",
                (
                    "Landroid/content/ClipData;",
                    "Ljava/lang/String;",
                    "Ljava/lang/String;",
                    "I",
                    "I",
                ),
            ),
            "setPrimaryClip",
        ),
        (
            "Landroid/os/ServiceManager;",
            ("Landroid/os/IBinder;", ("Ljava/lang/String;",)),
            "getService",
        ),
        ("Landroid/util/Base64;", ("[B", ("Ljava/lang/String;", "I")), "decode"),
        ("Ljava/lang/String;", ("V", ("[B", "Ljava/lang/String;")), "<init>"),
    ]
    raw_methods.sort(
        key=lambda m: (type_idx[m[0]], str_idx[m[2]], proto_idx[m[1]])
    )
    meth_idx = {(m[0], m[2]): i for i, m in enumerate(raw_methods)}

    insns: list[int] = []

    def emit(*words: int) -> None:
        insns.extend(w & 0xFFFF for w in words)

    # const/4 v0, 0
    emit(0x0012)
    # aget-object v1, v7, v0
    emit(0x0146, 0x0007)
    # invoke-static {v1, v0}, Base64.decode
    emit(0x2071, meth_idx[("Landroid/util/Base64;", "decode")], 0x0001)
    # move-result-object v1
    emit(0x010C)
    # const-string v2, "UTF-8"
    emit(0x021A, str_idx["UTF-8"])
    # new-instance v3, Ljava/lang/String;
    emit(0x0322, type_idx["Ljava/lang/String;"])
    # invoke-direct {v3, v1, v2}, String.<init>
    emit(0x3070, meth_idx[("Ljava/lang/String;", "<init>")], 0x0213)
    # const-string v1, "text"
    emit(0x011A, str_idx["text"])
    # invoke-static {v1, v3}, ClipData.newPlainText
    emit(0x2071, meth_idx[("Landroid/content/ClipData;", "newPlainText")], 0x0031)
    # move-result-object v2
    emit(0x020C)
    # const-string v1, "clipboard"
    emit(0x011A, str_idx["clipboard"])
    # invoke-static {v1}, ServiceManager.getService
    emit(0x1071, meth_idx[("Landroid/os/ServiceManager;", "getService")], 0x0001)
    # move-result-object v1
    emit(0x010C)
    # invoke-static {v1}, IClipboard$Stub.asInterface
    emit(0x1071, meth_idx[("Landroid/content/IClipboard$Stub;", "asInterface")], 0x0001)
    # move-result-object v1
    emit(0x010C)
    # const-string v3, "com.android.shell"
    emit(0x031A, str_idx["com.android.shell"])
    # const/4 v4, 0 ; const/4 v5, 0 ; const/4 v6, 0
    emit(0x0412, 0x0512, 0x0612)
    # invoke-interface/range {v1 .. v6}, IClipboard.setPrimaryClip
    emit(0x0678, meth_idx[("Landroid/content/IClipboard;", "setPrimaryClip")], 0x0001)
    # return-void
    emit(0x000E)

    insns_bytes = struct.pack(f"<{len(insns)}H", *insns)
    code_item = struct.pack(
        "<HHHHI",
        8,  # registers_size (v0..v7)
        1,  # ins_size (String[] args in v7)
        6,  # outs_size
        0,  # tries_size
        0,  # debug_info_off
    ) + struct.pack("<I", len(insns)) + insns_bytes

    header_size = 0x70
    string_ids_off = header_size
    type_ids_off = string_ids_off + len(strings) * 4
    proto_ids_off = type_ids_off + len(type_descriptors) * 4
    method_ids_off = proto_ids_off + len(raw_protos) * 12
    class_defs_off = method_ids_off + len(raw_methods) * 8
    data_off = class_defs_off + 32

    data = bytearray()

    def data_pos() -> int:
        return data_off + len(data)

    proto_param_offs: list[int] = []
    for _, _, params in raw_protos:
        if not params:
            proto_param_offs.append(0)
        else:
            _align4(data)
            proto_param_offs.append(data_pos())
            data.extend(struct.pack("<I", len(params)))
            for pt in params:
                data.extend(struct.pack("<H", type_idx[pt]))
            _align4(data)

    _align4(data)
    code_item_off = data_pos()
    data.extend(code_item)
    _align4(data)

    string_data_offs: list[int] = []
    for s in strings:
        string_data_offs.append(data_pos())
        data.extend(_mutf8_string_data(s))

    class_data_off = data_pos()
    main_idx = meth_idx[("LPfClip;", "main")]
    data.extend(_uleb128(0))
    data.extend(_uleb128(0))
    data.extend(_uleb128(1))
    data.extend(_uleb128(0))
    data.extend(_uleb128(main_idx))
    data.extend(_uleb128(0x0009))
    data.extend(_uleb128(code_item_off))

    _align4(data)
    map_off = data_pos()
    map_items: list[tuple[int, int, int]] = [
        (0x0000, 1, 0),
        (0x0001, len(strings), string_ids_off),
        (0x0002, len(type_descriptors), type_ids_off),
        (0x0003, len(raw_protos), proto_ids_off),
        (0x0005, len(raw_methods), method_ids_off),
        (0x0006, 1, class_defs_off),
    ]
    non_empty_param_offs = [o for o in proto_param_offs if o != 0]
    if non_empty_param_offs:
        map_items.append((0x1001, len(non_empty_param_offs), non_empty_param_offs[0]))
    map_items.extend(
        [
            (0x2001, 1, code_item_off),
            (0x2002, len(strings), string_data_offs[0]),
            (0x2000, 1, class_data_off),
            (0x1000, 1, map_off),
        ]
    )
    map_items.sort(key=lambda item: item[2])
    data.extend(struct.pack("<I", len(map_items)))
    for item_type, item_size, item_off in map_items:
        data.extend(struct.pack("<HHII", item_type, 0, item_size, item_off))
    _align4(data)

    file_size = data_off + len(data)
    data_size = len(data)

    dex = bytearray()
    dex.extend(b"dex\n035\x00")
    dex.extend(b"\x00" * 4)
    dex.extend(b"\x00" * 20)
    dex.extend(
        struct.pack(
            "<IIIIIIIIIIIIIIIIIIII",
            file_size,
            header_size,
            0x12345678,
            0,
            0,
            map_off,
            len(strings),
            string_ids_off,
            len(type_descriptors),
            type_ids_off,
            len(raw_protos),
            proto_ids_off,
            0,
            0,
            len(raw_methods),
            method_ids_off,
            1,
            class_defs_off,
            data_size,
            data_off,
        )
    )

    for off in string_data_offs:
        dex.extend(struct.pack("<I", off))
    for td in type_descriptors:
        dex.extend(struct.pack("<I", str_idx[td]))
    for (shorty, ret_t, _), p_off in zip(raw_protos, proto_param_offs, strict=True):
        dex.extend(struct.pack("<III", str_idx[shorty], type_idx[ret_t], p_off))
    for cls_t, proto_key, m_name in raw_methods:
        dex.extend(
            struct.pack("<HHI", type_idx[cls_t], proto_idx[proto_key], str_idx[m_name])
        )

    NO_INDEX = 0xFFFFFFFF
    dex.extend(
        struct.pack(
            "<IIIIIIII",
            type_idx["LPfClip;"],
            0x0001,
            type_idx["Ljava/lang/Object;"],
            0,
            NO_INDEX,
            0,
            class_data_off,
            0,
        )
    )
    dex.extend(data)

    assert len(dex) == file_size
    sha1_digest = hashlib.sha1(dex[32:]).digest()
    dex[12:32] = sha1_digest
    adler = zlib.adler32(dex[12:]) & 0xFFFFFFFF
    dex[8:12] = struct.pack("<I", adler)
    return bytes(dex)


def main() -> None:
    out_path = (
        Path(__file__).resolve().parents[1] / "cmd" / "phonefarm-agent" / "pf_clip.dex"
    )
    raw = build_pf_clip_dex()
    out_path.write_bytes(raw)
    print(f"Generated {out_path} ({len(raw)} bytes)")


if __name__ == "__main__":
    main()
