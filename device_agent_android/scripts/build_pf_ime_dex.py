#!/usr/bin/env python3
"""Deterministic pure-Python Dalvik DEX builder for `PfIme` on-device UI & JPEG frame daemon.

Generates a ~3.8 KB spec-compliant `pf_ime.dex` (`dex\\n035\\0`) embedded into `phonefarm-agent`.
Supports two modes:
1. Single-shot CLI (`PfIme <dumpPath>`):
   Connects `UiAutomationShellWrapper`, performs a fast `waitForIdle(60ms, 320ms)`, sets
   `FLAG_RETRIEVE_INTERACTIVE_WINDOWS (0x40) | FLAG_INCLUDE_NOT_IMPORTANT_VIEWS (0x02)`, dumps
   all interactive windows (including `TYPE_INPUT_METHOD` Gboard and Chrome WebView DOM) via
   `AccessibilityNodeInfoDumper.dumpWindowsToFile`, and disconnects.
2. Persistent multi-core high-FPS daemon (`PfIme --daemon <dumpPath>`):
   Keeps `UiAutomation` connected across frames and window dumps, redirects `System.out` to
   `System.err`, runs 3 staggered daemon worker threads (`UiAutomation.takeScreenshot()` ->
   `Bitmap.copy(ARGB_8888, false)` -> `Bitmap.createScaledBitmap(w/2, h/2, true)` ->
   `Bitmap.compress(JPEG, 72)`) overlapping across CPU cores (0% CPU when idle!), and serves
   1-byte commands from `stdin` with `[4-byte BE length][payload]` responses on raw `stdout`:
   - `'F'` (`0x46`): returns fresh monotonic `540x1212` JPEG frame (~15-24 FPS!).
   - `'D'` (`0x44`): dumps all interactive windows to `dumpPath` and writes `[0]` ACK.
"""

from __future__ import annotations

import hashlib
import struct
import zlib
from collections.abc import Callable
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


def _shorty_char(type_desc: str) -> str:
    if type_desc.startswith("L") or type_desc.startswith("["):
        return "L"
    return type_desc


def _make_shorty(ret_t: str, params: tuple[str, ...]) -> str:
    return _shorty_char(ret_t) + "".join(_shorty_char(p) for p in params)


class _MethodAsm:
    def __init__(
        self,
        str_idx: dict[str, int],
        type_idx: dict[str, int],
        field_idx: dict[tuple[str, str], int],
        meth_idx: dict[tuple[str, str], int],
    ) -> None:
        self.str_idx = str_idx
        self.type_idx = type_idx
        self.field_idx = field_idx
        self.meth_idx = meth_idx
        self.insns: list[int] = []
        self.labels: dict[str, int] = {}
        self.patches: list[tuple[int, str]] = []

    def emit(self, *words: int) -> None:
        self.insns.extend(w & 0xFFFF for w in words)

    def mark(self, name: str) -> None:
        assert name not in self.labels, f"duplicate label {name}"
        self.labels[name] = len(self.insns)

    def const4(self, dst: int, val: int) -> None:
        assert 0 <= dst <= 15 and -8 <= val <= 7
        self.emit(0x0012 | (dst << 8) | ((val & 0xF) << 12))

    def const16(self, dst: int, val: int) -> None:
        assert 0 <= dst <= 255
        self.emit(0x0013 | (dst << 8), val & 0xFFFF)

    def const_high16(self, dst: int, high16: int) -> None:
        assert 0 <= dst <= 255
        self.emit(0x0015 | (dst << 8), high16 & 0xFFFF)

    def const_wide16(self, dst: int, val: int) -> None:
        assert 0 <= dst <= 254
        self.emit(0x0016 | (dst << 8), val & 0xFFFF)

    def const_string(self, dst: int, literal: str) -> None:
        self.emit(0x001A | (dst << 8), self.str_idx[literal])

    def move_object(self, dst: int, src: int) -> None:
        assert 0 <= dst <= 15 and 0 <= src <= 15
        self.emit(0x0007 | (dst << 8) | (src << 12))

    def move_result(self, dst: int) -> None:
        self.emit(0x000A | (dst << 8))

    def move_result_wide(self, dst: int) -> None:
        self.emit(0x000B | (dst << 8))

    def move_result_object(self, dst: int) -> None:
        self.emit(0x000C | (dst << 8))

    def return_void(self) -> None:
        self.emit(0x000E)

    def check_cast(self, reg: int, cls: str) -> None:
        self.emit(0x001F | (reg << 8), self.type_idx[cls])

    def array_length(self, dst: int, arr: int) -> None:
        assert 0 <= dst <= 15 and 0 <= arr <= 15
        self.emit(0x0021 | (dst << 8) | (arr << 12))

    def new_instance(self, dst: int, cls: str) -> None:
        self.emit(0x0022 | (dst << 8), self.type_idx[cls])

    def cmp_long(self, dst: int, a: int, b: int) -> None:
        self.emit(0x0031 | (dst << 8), (b << 8) | a)

    def aget_object(self, dst: int, arr: int, idx_reg: int) -> None:
        self.emit(0x0046 | (dst << 8), (idx_reg << 8) | arr)

    def iget(self, dst: int, obj: int, cls: str, fname: str) -> None:
        assert 0 <= dst <= 15 and 0 <= obj <= 15
        self.emit(0x0052 | (dst << 8) | (obj << 12), self.field_idx[(cls, fname)])

    def iput(self, src: int, obj: int, cls: str, fname: str) -> None:
        assert 0 <= src <= 15 and 0 <= obj <= 15
        self.emit(0x0059 | (src << 8) | (obj << 12), self.field_idx[(cls, fname)])

    def sget_object(self, dst: int, cls: str, fname: str) -> None:
        self.emit(0x0062 | (dst << 8), self.field_idx[(cls, fname)])

    def sput_object(self, src: int, cls: str, fname: str) -> None:
        self.emit(0x0069 | (src << 8), self.field_idx[(cls, fname)])

    def or_int(self, dst: int, a: int, b: int) -> None:
        self.emit(0x0096 | (dst << 8), (b << 8) | a)

    def shr_int(self, dst: int, a: int, b: int) -> None:
        self.emit(0x0099 | (dst << 8), (b << 8) | a)

    def sub_long(self, dst: int, a: int, b: int) -> None:
        self.emit(0x009C | (dst << 8), (b << 8) | a)

    def _invoke35c(self, op: int, midx: int, regs: tuple[int, ...]) -> None:
        count = len(regs)
        assert 0 <= count <= 5
        for r in regs:
            assert 0 <= r <= 15
        g = regs[4] if count == 5 else 0
        w0 = op | (g << 8) | (count << 12)
        w2 = 0
        for i in range(min(count, 4)):
            w2 |= (regs[i] & 0xF) << (4 * i)
        self.emit(w0, midx, w2)

    def invoke_virtual(self, cls: str, mname: str, *regs: int) -> None:
        self._invoke35c(0x6E, self.meth_idx[(cls, mname)], regs)

    def invoke_direct(self, cls: str, mname: str, *regs: int) -> None:
        self._invoke35c(0x70, self.meth_idx[(cls, mname)], regs)

    def invoke_static(self, cls: str, mname: str, *regs: int) -> None:
        self._invoke35c(0x71, self.meth_idx[(cls, mname)], regs)

    def invoke_virtual_range(self, cls: str, mname: str, first_reg: int, count: int) -> None:
        self.emit(0x0074 | (count << 8), self.meth_idx[(cls, mname)], first_reg)

    def goto16(self, target: str) -> None:
        pc = len(self.insns)
        self.patches.append((pc, target))
        self.emit(0x0029, 0)

    def if_eqz(self, reg: int, target: str) -> None:
        pc = len(self.insns)
        self.patches.append((pc, target))
        self.emit(0x0038 | (reg << 8), 0)

    def if_nez(self, reg: int, target: str) -> None:
        pc = len(self.insns)
        self.patches.append((pc, target))
        self.emit(0x0039 | (reg << 8), 0)

    def if_ltz(self, reg: int, target: str) -> None:
        pc = len(self.insns)
        self.patches.append((pc, target))
        self.emit(0x003A | (reg << 8), 0)

    def if_lez(self, reg: int, target: str) -> None:
        pc = len(self.insns)
        self.patches.append((pc, target))
        self.emit(0x003D | (reg << 8), 0)

    def if_eq(self, reg_a: int, reg_b: int, target: str) -> None:
        assert 0 <= reg_a <= 15 and 0 <= reg_b <= 15
        pc = len(self.insns)
        self.patches.append((pc, target))
        self.emit(0x0032 | (reg_a << 8) | (reg_b << 12), 0)

    def if_le(self, reg_a: int, reg_b: int, target: str) -> None:
        assert 0 <= reg_a <= 15 and 0 <= reg_b <= 15
        pc = len(self.insns)
        self.patches.append((pc, target))
        self.emit(0x0037 | (reg_a << 8) | (reg_b << 12), 0)

    def build_code_item(self, registers_size: int, ins_size: int, outs_size: int) -> bytes:
        for branch_pc, target_name in self.patches:
            assert target_name in self.labels, f"missing label {target_name}"
            rel = self.labels[target_name] - branch_pc
            assert -32768 <= rel <= 32767 and rel != 0
            self.insns[branch_pc + 1] = rel & 0xFFFF
        insns_bytes = struct.pack(f"<{len(self.insns)}H", *self.insns)
        return (
            struct.pack("<HHHHI", registers_size, ins_size, outs_size, 0, 0)
            + struct.pack("<I", len(self.insns))
            + insns_bytes
        )


def build_pf_ime_dex() -> bytes:
    pf_cls = "LPfIme;"
    obj_cls = "Ljava/lang/Object;"
    runnable_cls = "Ljava/lang/Runnable;"
    thread_cls = "Ljava/lang/Thread;"
    str_cls = "Ljava/lang/String;"
    str_arr_cls = "[Ljava/lang/String;"
    byte_arr_cls = "[B"
    sys_cls = "Ljava/lang/System;"
    file_cls = "Ljava/io/File;"
    in_cls = "Ljava/io/InputStream;"
    out_cls = "Ljava/io/OutputStream;"
    ps_cls = "Ljava/io/PrintStream;"
    baos_cls = "Ljava/io/ByteArrayOutputStream;"
    dos_cls = "Ljava/io/DataOutputStream;"
    sem_cls = "Ljava/util/concurrent/Semaphore;"
    aint_cls = "Ljava/util/concurrent/atomic/AtomicInteger;"
    along_cls = "Ljava/util/concurrent/atomic/AtomicLong;"
    aref_cls = "Ljava/util/concurrent/atomic/AtomicReference;"
    wrapper_cls = "Lcom/android/uiautomator/core/UiAutomationShellWrapper;"
    uiauto_cls = "Landroid/app/UiAutomation;"
    svcinfo_cls = "Landroid/accessibilityservice/AccessibilityServiceInfo;"
    sparse_cls = "Landroid/util/SparseArray;"
    dmg_cls = "Landroid/hardware/display/DisplayManagerGlobal;"
    dumper_cls = "Lcom/android/uiautomator/core/AccessibilityNodeInfoDumper;"
    bmp_cls = "Landroid/graphics/Bitmap;"
    bmp_cfg_cls = "Landroid/graphics/Bitmap$Config;"
    bmp_fmt_cls = "Landroid/graphics/Bitmap$CompressFormat;"

    type_set = {
        "I",
        "J",
        "V",
        "Z",
        byte_arr_cls,
        str_arr_cls,
        pf_cls,
        obj_cls,
        runnable_cls,
        thread_cls,
        str_cls,
        sys_cls,
        file_cls,
        in_cls,
        out_cls,
        ps_cls,
        baos_cls,
        dos_cls,
        sem_cls,
        aint_cls,
        along_cls,
        aref_cls,
        wrapper_cls,
        uiauto_cls,
        svcinfo_cls,
        sparse_cls,
        dmg_cls,
        dumper_cls,
        bmp_cls,
        bmp_cfg_cls,
        bmp_fmt_cls,
    }

    pf_static_field_defs = [
        (pf_cls, uiauto_cls, "sUi"),
        (pf_cls, sem_cls, "sWorkSem"),
        (pf_cls, sem_cls, "sReadySem"),
        (pf_cls, aint_cls, "sGenSeq"),
        (pf_cls, aint_cls, "sBestGen"),
        (pf_cls, aref_cls, "sLatestJpg"),
        (pf_cls, along_cls, "sLatestTimeMs"),
    ]

    raw_fields = [
        *pf_static_field_defs,
        (svcinfo_cls, "I", "flags"),
        (bmp_fmt_cls, bmp_fmt_cls, "JPEG"),
        (bmp_cfg_cls, bmp_cfg_cls, "ARGB_8888"),
        (sys_cls, in_cls, "in"),
        (sys_cls, ps_cls, "out"),
        (sys_cls, ps_cls, "err"),
    ]

    raw_methods = [
        (pf_cls, ("V", ()), "<init>"),
        (pf_cls, ("V", (str_arr_cls,)), "main"),
        (pf_cls, ("V", ()), "run"),
        (obj_cls, ("V", ()), "<init>"),
        (thread_cls, ("V", (runnable_cls,)), "<init>"),
        (thread_cls, ("V", ("Z",)), "setDaemon"),
        (thread_cls, ("V", ()), "start"),
        (thread_cls, ("V", ("J",)), "sleep"),
        (str_cls, ("Z", (obj_cls,)), "equals"),
        (file_cls, ("V", (str_cls,)), "<init>"),
        (sys_cls, ("V", (ps_cls,)), "setOut"),
        (sys_cls, ("J", ()), "currentTimeMillis"),
        (in_cls, ("I", ()), "read"),
        (baos_cls, ("V", ("I",)), "<init>"),
        (baos_cls, ("V", ()), "reset"),
        (baos_cls, (byte_arr_cls, ()), "toByteArray"),
        (dos_cls, ("V", (out_cls,)), "<init>"),
        (dos_cls, ("V", ("I",)), "writeInt"),
        (dos_cls, ("V", (byte_arr_cls, "I", "I")), "write"),
        (dos_cls, ("V", ()), "flush"),
        (sem_cls, ("V", ("I",)), "<init>"),
        (sem_cls, ("V", ()), "acquire"),
        (sem_cls, ("Z", ()), "tryAcquire"),
        (sem_cls, ("V", ()), "release"),
        (aint_cls, ("V", ("I",)), "<init>"),
        (aint_cls, ("I", ()), "get"),
        (aint_cls, ("I", ()), "incrementAndGet"),
        (aint_cls, ("Z", ("I", "I")), "compareAndSet"),
        (along_cls, ("V", ("J",)), "<init>"),
        (along_cls, ("J", ()), "get"),
        (along_cls, ("V", ("J",)), "set"),
        (aref_cls, ("V", ()), "<init>"),
        (aref_cls, (obj_cls, ()), "get"),
        (aref_cls, ("V", (obj_cls,)), "set"),
        (wrapper_cls, ("V", ()), "<init>"),
        (wrapper_cls, ("V", ()), "connect"),
        (wrapper_cls, ("V", ()), "disconnect"),
        (wrapper_cls, ("V", ("Z",)), "setCompressedLayoutHierarchy"),
        (wrapper_cls, (uiauto_cls, ()), "getUiAutomation"),
        (uiauto_cls, ("V", ("J", "J")), "waitForIdle"),
        (uiauto_cls, (svcinfo_cls, ()), "getServiceInfo"),
        (uiauto_cls, ("V", (svcinfo_cls,)), "setServiceInfo"),
        (uiauto_cls, (sparse_cls, ()), "getWindowsOnAllDisplays"),
        (uiauto_cls, (bmp_cls, ()), "takeScreenshot"),
        (bmp_cls, (bmp_cls, (bmp_cfg_cls, "Z")), "copy"),
        (bmp_cls, ("I", ()), "getWidth"),
        (bmp_cls, ("I", ()), "getHeight"),
        (bmp_cls, (bmp_cls, (bmp_cls, "I", "I", "Z")), "createScaledBitmap"),
        (bmp_cls, ("Z", (bmp_fmt_cls, "I", out_cls)), "compress"),
        (bmp_cls, ("V", ()), "recycle"),
        (dmg_cls, (dmg_cls, ()), "getInstance"),
        (dumper_cls, ("V", (sparse_cls, file_cls, dmg_cls)), "dumpWindowsToFile"),
    ]

    proto_keys = {m[1] for m in raw_methods}
    raw_protos = [(_make_shorty(ret_t, params), ret_t, params) for ret_t, params in proto_keys]

    string_set: set[str] = {"--daemon"}
    string_set.update(type_set)
    for _, _, fname in raw_fields:
        string_set.add(fname)
    for _, _, mname in raw_methods:
        string_set.add(mname)
    for shorty, _, _ in raw_protos:
        string_set.add(shorty)

    strings = sorted(string_set)
    str_idx = {s: i for i, s in enumerate(strings)}

    type_descriptors = sorted(type_set, key=lambda t: str_idx[t])
    type_idx = {t: i for i, t in enumerate(type_descriptors)}

    raw_protos.sort(key=lambda p: (type_idx[p[1]], tuple(type_idx[t] for t in p[2])))
    proto_idx = {(p[1], p[2]): i for i, p in enumerate(raw_protos)}

    raw_fields.sort(key=lambda f: (type_idx[f[0]], str_idx[f[2]], type_idx[f[1]]))
    field_idx = {(f[0], f[2]): i for i, f in enumerate(raw_fields)}

    raw_methods.sort(key=lambda m: (type_idx[m[0]], str_idx[m[2]], proto_idx[m[1]]))
    meth_idx = {(m[0], m[2]): i for i, m in enumerate(raw_methods)}

    def new_asm() -> _MethodAsm:
        return _MethodAsm(str_idx, type_idx, field_idx, meth_idx)

    # 1. PfIme.<init>()V
    init_asm = new_asm()
    init_asm.invoke_direct(obj_cls, "<init>", 0)
    init_asm.return_void()
    init_code = init_asm.build_code_item(registers_size=1, ins_size=1, outs_size=1)

    # 2. PfIme.run()V (background JPEG worker thread)
    run_asm = new_asm()
    run_asm.new_instance(0, baos_cls)
    run_asm.const_high16(1, 0x0001)  # 65536
    run_asm.invoke_direct(baos_cls, "<init>", 0, 1)

    run_asm.mark("worker_loop")
    run_asm.sget_object(1, pf_cls, "sWorkSem")
    run_asm.invoke_virtual(sem_cls, "acquire", 1)
    run_asm.sget_object(1, pf_cls, "sGenSeq")
    run_asm.invoke_virtual(aint_cls, "incrementAndGet", 1)
    run_asm.move_result(1)  # v1 = myGen

    run_asm.sget_object(2, pf_cls, "sUi")
    run_asm.invoke_virtual(uiauto_cls, "takeScreenshot", 2)
    run_asm.move_result_object(2)  # v2 = rawBmp
    run_asm.if_eqz(2, "worker_done")

    run_asm.sget_object(3, bmp_cfg_cls, "ARGB_8888")
    run_asm.const4(4, 0)
    run_asm.invoke_virtual(bmp_cls, "copy", 2, 3, 4)
    run_asm.move_result_object(5)  # v5 = swBmp
    run_asm.invoke_virtual(bmp_cls, "recycle", 2)
    run_asm.if_eqz(5, "worker_done")

    run_asm.invoke_virtual(bmp_cls, "getWidth", 5)
    run_asm.move_result(3)
    run_asm.invoke_virtual(bmp_cls, "getHeight", 5)
    run_asm.move_result(4)
    run_asm.const4(6, 1)
    run_asm.shr_int(3, 3, 6)
    run_asm.shr_int(4, 4, 6)
    run_asm.invoke_static(bmp_cls, "createScaledBitmap", 5, 3, 4, 6)
    run_asm.move_result_object(7)  # v7 = scaledBmp
    run_asm.if_eq(7, 5, "skip_sw_rec")
    run_asm.invoke_virtual(bmp_cls, "recycle", 5)

    run_asm.mark("skip_sw_rec")
    run_asm.if_eqz(7, "worker_done")
    run_asm.invoke_virtual(baos_cls, "reset", 0)
    run_asm.sget_object(3, bmp_fmt_cls, "JPEG")
    run_asm.const16(4, 72)
    run_asm.invoke_virtual(bmp_cls, "compress", 7, 3, 4, 0)
    run_asm.invoke_virtual(bmp_cls, "recycle", 7)
    run_asm.invoke_virtual(baos_cls, "toByteArray", 0)
    run_asm.move_result_object(8)  # v8 = byte[] jpg

    run_asm.mark("cas_loop")
    run_asm.sget_object(3, pf_cls, "sBestGen")
    run_asm.invoke_virtual(aint_cls, "get", 3)
    run_asm.move_result(4)  # v4 = curBest
    run_asm.if_le(1, 4, "worker_done")
    run_asm.invoke_virtual(aint_cls, "compareAndSet", 3, 4, 1)
    run_asm.move_result(6)
    run_asm.if_eqz(6, "cas_loop")

    run_asm.sget_object(3, pf_cls, "sLatestJpg")
    run_asm.invoke_virtual(aref_cls, "set", 3, 8)
    run_asm.invoke_static(sys_cls, "currentTimeMillis")
    run_asm.move_result_wide(9)  # v9:v10 = nowMs
    run_asm.sget_object(3, pf_cls, "sLatestTimeMs")
    run_asm.invoke_virtual(along_cls, "set", 3, 9, 10)

    run_asm.mark("worker_done")
    run_asm.sget_object(3, pf_cls, "sReadySem")
    run_asm.invoke_virtual(sem_cls, "release", 3)
    run_asm.goto16("worker_loop")
    run_code = run_asm.build_code_item(registers_size=13, ins_size=1, outs_size=4)

    # 3. PfIme.main(String[] args)V (v15 = args)
    m = new_asm()
    m.const4(6, 0)
    m.aget_object(7, 15, 6)
    m.const_string(8, "--daemon")
    m.invoke_virtual(str_cls, "equals", 8, 7)
    m.move_result(3)  # v3 = isDaemon
    m.if_eqz(3, "single_arg_path")
    m.const4(6, 1)
    m.aget_object(7, 15, 6)

    m.mark("single_arg_path")
    m.new_instance(1, file_cls)
    m.invoke_direct(file_cls, "<init>", 1, 7)

    m.new_instance(0, wrapper_cls)
    m.invoke_direct(wrapper_cls, "<init>", 0)
    m.invoke_virtual(wrapper_cls, "connect", 0)
    m.const4(6, 0)
    m.invoke_virtual(wrapper_cls, "setCompressedLayoutHierarchy", 0, 6)
    m.invoke_virtual(wrapper_cls, "getUiAutomation", 0)
    m.move_result_object(2)

    m.invoke_virtual(uiauto_cls, "getServiceInfo", 2)
    m.move_result_object(6)
    m.iget(7, 6, svcinfo_cls, "flags")
    m.const16(8, 0x0042)
    m.or_int(7, 7, 8)
    m.iput(7, 6, svcinfo_cls, "flags")
    m.invoke_virtual(uiauto_cls, "setServiceInfo", 2, 6)

    m.if_nez(3, "daemon_init")

    # Single-shot CLI mode: PfIme <dumpPath>
    m.move_object(6, 2)
    m.const_wide16(7, 60)
    m.const_wide16(9, 320)
    m.invoke_virtual_range(uiauto_cls, "waitForIdle", 6, 5)
    m.invoke_virtual(uiauto_cls, "getWindowsOnAllDisplays", 2)
    m.move_result_object(6)
    m.invoke_static(dmg_cls, "getInstance")
    m.move_result_object(7)
    m.invoke_static(dumper_cls, "dumpWindowsToFile", 6, 1, 7)
    m.invoke_virtual(wrapper_cls, "disconnect", 0)
    m.return_void()

    # Daemon mode: PfIme --daemon <dumpPath>
    m.mark("daemon_init")
    m.sget_object(6, sys_cls, "out")
    m.sget_object(7, sys_cls, "err")
    m.invoke_static(sys_cls, "setOut", 7)
    m.new_instance(4, dos_cls)
    m.invoke_direct(dos_cls, "<init>", 4, 6)
    m.sget_object(3, sys_cls, "in")

    m.sput_object(2, pf_cls, "sUi")

    m.new_instance(6, sem_cls)
    m.const4(7, 0)
    m.invoke_direct(sem_cls, "<init>", 6, 7)
    m.sput_object(6, pf_cls, "sWorkSem")

    m.new_instance(6, sem_cls)
    m.const4(7, 0)
    m.invoke_direct(sem_cls, "<init>", 6, 7)
    m.sput_object(6, pf_cls, "sReadySem")

    m.new_instance(6, aint_cls)
    m.const4(7, 0)
    m.invoke_direct(aint_cls, "<init>", 6, 7)
    m.sput_object(6, pf_cls, "sGenSeq")

    m.new_instance(6, aint_cls)
    m.const4(7, 0)
    m.invoke_direct(aint_cls, "<init>", 6, 7)
    m.sput_object(6, pf_cls, "sBestGen")

    m.new_instance(6, aref_cls)
    m.invoke_direct(aref_cls, "<init>", 6)
    m.sput_object(6, pf_cls, "sLatestJpg")

    m.new_instance(6, along_cls)
    m.const_wide16(7, 0)
    m.invoke_direct(along_cls, "<init>", 6, 7, 8)
    m.sput_object(6, pf_cls, "sLatestTimeMs")

    # Spawn 3 daemon worker threads
    for _ in range(3):
        m.new_instance(6, pf_cls)
        m.invoke_direct(pf_cls, "<init>", 6)
        m.new_instance(7, thread_cls)
        m.invoke_direct(thread_cls, "<init>", 7, 6)
        m.const4(8, 1)
        m.invoke_virtual(thread_cls, "setDaemon", 7, 8)
        m.invoke_virtual(thread_cls, "start", 7)

    m.const4(5, 0)  # v5 = primed (0 or 1)

    m.mark("daemon_loop")
    m.invoke_virtual(in_cls, "read", 3)
    m.move_result(6)
    m.if_ltz(6, "daemon_cleanup")
    m.const16(7, 0x0046)  # 'F'
    m.if_eq(6, 7, "handle_frame")
    m.const16(7, 0x0044)  # 'D'
    m.if_eq(6, 7, "handle_dump")
    m.goto16("daemon_loop")

    m.mark("handle_frame")
    m.if_nez(5, "already_primed")
    m.const4(5, 1)
    m.sget_object(6, pf_cls, "sWorkSem")
    m.invoke_virtual(sem_cls, "release", 6)
    m.const_wide16(7, 38)
    m.invoke_static(thread_cls, "sleep", 7, 8)
    m.invoke_virtual(sem_cls, "release", 6)
    m.invoke_static(thread_cls, "sleep", 7, 8)
    m.invoke_virtual(sem_cls, "release", 6)
    m.goto16("wait_next_frame")

    m.mark("already_primed")
    m.invoke_static(sys_cls, "currentTimeMillis")
    m.move_result_wide(8)  # v8:v9 = nowMs

    m.mark("drain_loop")
    m.sget_object(6, pf_cls, "sReadySem")
    m.invoke_virtual(sem_cls, "tryAcquire", 6)
    m.move_result(7)
    m.if_eqz(7, "wait_next_frame")
    m.sget_object(6, pf_cls, "sWorkSem")
    m.invoke_virtual(sem_cls, "release", 6)
    m.sget_object(6, pf_cls, "sLatestTimeMs")
    m.invoke_virtual(along_cls, "get", 6)
    m.move_result_wide(10)  # v10:v11 = latestMs
    m.sub_long(10, 8, 10)   # ageMs = nowMs - latestMs
    m.const_wide16(12, 260)
    m.cmp_long(7, 10, 12)
    m.if_lez(7, "send_latest_jpg")
    m.goto16("drain_loop")

    m.mark("wait_next_frame")
    m.sget_object(6, pf_cls, "sReadySem")
    m.invoke_virtual(sem_cls, "acquire", 6)
    m.sget_object(6, pf_cls, "sWorkSem")
    m.invoke_virtual(sem_cls, "release", 6)

    m.mark("send_latest_jpg")
    m.sget_object(6, pf_cls, "sLatestJpg")
    m.invoke_virtual(aref_cls, "get", 6)
    m.move_result_object(6)
    m.if_eqz(6, "write_empty")
    m.check_cast(6, byte_arr_cls)
    m.array_length(8, 6)
    m.const4(7, 0)
    m.invoke_virtual(dos_cls, "writeInt", 4, 8)
    m.invoke_virtual(dos_cls, "write", 4, 6, 7, 8)
    m.invoke_virtual(dos_cls, "flush", 4)
    m.goto16("daemon_loop")

    m.mark("handle_dump")
    m.invoke_virtual(uiauto_cls, "getWindowsOnAllDisplays", 2)
    m.move_result_object(6)
    m.if_eqz(6, "write_empty")
    m.invoke_static(dmg_cls, "getInstance")
    m.move_result_object(7)
    m.invoke_static(dumper_cls, "dumpWindowsToFile", 6, 1, 7)

    m.mark("write_empty")
    m.const4(6, 0)
    m.invoke_virtual(dos_cls, "writeInt", 4, 6)
    m.invoke_virtual(dos_cls, "flush", 4)
    m.goto16("daemon_loop")

    m.mark("daemon_cleanup")
    m.invoke_virtual(wrapper_cls, "disconnect", 0)
    m.return_void()
    main_code = m.build_code_item(registers_size=16, ins_size=1, outs_size=5)

    header_size = 0x70
    string_ids_off = header_size
    type_ids_off = string_ids_off + len(strings) * 4
    proto_ids_off = type_ids_off + len(type_descriptors) * 4
    field_ids_off = proto_ids_off + len(raw_protos) * 12
    method_ids_off = field_ids_off + len(raw_fields) * 8
    class_defs_off = method_ids_off + len(raw_methods) * 8
    data_off = class_defs_off + 32

    data = bytearray()
    data_pos: Callable[[], int] = lambda: data_off + len(data)

    # All type_lists (proto parameters + class interfaces) placed contiguously for map_list 0x1001
    type_list_offs: list[int] = []
    proto_param_offs: list[int] = []
    for _, _, params in raw_protos:
        if not params:
            proto_param_offs.append(0)
        else:
            _align4(data)
            off = data_pos()
            proto_param_offs.append(off)
            type_list_offs.append(off)
            data.extend(struct.pack("<I", len(params)))
            for pt in params:
                data.extend(struct.pack("<H", type_idx[pt]))
            _align4(data)

    _align4(data)
    interfaces_off = data_pos()
    type_list_offs.append(interfaces_off)
    data.extend(struct.pack("<IH", 1, type_idx[runnable_cls]))
    _align4(data)

    # All code_items placed contiguously for map_list 0x2001
    code_offs: dict[str, int] = {}
    for mname, cbytes in (("<init>", init_code), ("main", main_code), ("run", run_code)):
        _align4(data)
        code_offs[mname] = data_pos()
        data.extend(cbytes)
        _align4(data)
    first_code_off = min(code_offs.values())

    string_data_offs: list[int] = []
    for s in strings:
        string_data_offs.append(data_pos())
        data.extend(_mutf8_string_data(s))

    class_data_off = data_pos()
    pf_static_fidxs = sorted(field_idx[(c, fn)] for c, _, fn in pf_static_field_defs)
    direct_methods = sorted(
        [
            (meth_idx[(pf_cls, "<init>")], 0x10001, code_offs["<init>"]),
            (meth_idx[(pf_cls, "main")], 0x0009, code_offs["main"]),
        ],
        key=lambda item: item[0],
    )
    virtual_methods = [
        (meth_idx[(pf_cls, "run")], 0x0001, code_offs["run"]),
    ]

    data.extend(_uleb128(len(pf_static_fidxs)))  # static_fields_size
    data.extend(_uleb128(0))                     # instance_fields_size
    data.extend(_uleb128(len(direct_methods)))   # direct_methods_size
    data.extend(_uleb128(len(virtual_methods)))  # virtual_methods_size

    prev_fidx = 0
    for fidx in pf_static_fidxs:
        data.extend(_uleb128(fidx - prev_fidx))
        data.extend(_uleb128(0x0008))  # ACC_STATIC
        prev_fidx = fidx

    prev_midx = 0
    for midx, acc, coff in direct_methods:
        data.extend(_uleb128(midx - prev_midx))
        data.extend(_uleb128(acc))
        data.extend(_uleb128(coff))
        prev_midx = midx

    prev_midx = 0
    for midx, acc, coff in virtual_methods:
        data.extend(_uleb128(midx - prev_midx))
        data.extend(_uleb128(acc))
        data.extend(_uleb128(coff))
        prev_midx = midx

    _align4(data)
    map_off = data_pos()
    map_items: list[tuple[int, int, int]] = [
        (0x0000, 1, 0),
        (0x0001, len(strings), string_ids_off),
        (0x0002, len(type_descriptors), type_ids_off),
        (0x0003, len(raw_protos), proto_ids_off),
        (0x0004, len(raw_fields), field_ids_off),
        (0x0005, len(raw_methods), method_ids_off),
        (0x0006, 1, class_defs_off),
        (0x1001, len(type_list_offs), type_list_offs[0]),
        (0x2001, 3, first_code_off),
        (0x2002, len(strings), string_data_offs[0]),
        (0x2000, 1, class_data_off),
        (0x1000, 1, map_off),
    ]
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
            len(raw_fields),
            field_ids_off,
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
    for cls_t, f_type, f_name in raw_fields:
        dex.extend(
            struct.pack("<HHI", type_idx[cls_t], type_idx[f_type], str_idx[f_name])
        )
    for cls_t, proto_key, m_name in raw_methods:
        dex.extend(
            struct.pack("<HHI", type_idx[cls_t], proto_idx[proto_key], str_idx[m_name])
        )

    no_index = 0xFFFFFFFF
    dex.extend(
        struct.pack(
            "<IIIIIIII",
            type_idx[pf_cls],
            0x0001,
            type_idx[obj_cls],
            interfaces_off,
            no_index,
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
        Path(__file__).resolve().parents[1] / "cmd" / "phonefarm-agent" / "pf_ime.dex"
    )
    raw = build_pf_ime_dex()
    out_path.write_bytes(raw)
    print(f"Generated {out_path} ({len(raw)} bytes)")


if __name__ == "__main__":
    main()
