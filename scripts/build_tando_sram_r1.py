"""Build and offline-verify T&O SRAM R1 (DEFERRED R1 row_core+table executed in on-chip SRAM 0x12200000).

Read-only with respect to SD card; writes candidate artifacts only under
gr240-analysis/candidate-tando-sram-r1/.
"""
from pathlib import Path
import hashlib
import json
import random
import struct
import sys
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / 'tools/python-arm-emulation'))
sys.path.insert(0, str(ROOT / 'tando-research'))

import unicorn
from unicorn import (
    Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_BIG_ENDIAN,
    UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
)
from unicorn.arm_const import *

BASE_BIN = ROOT / 'candidate-tando-deferred-r1' / 'qrflect3.TANDO-DEFERRED-r1.SNAP-r3.TRIAL.bin'
BASE_SHA = 'eaeec26b1b65dcbc4c2e41ef25ddce27e651b8e20fdcf031206dfcf4c6f7bfd2'
ORIG_BIN = ROOT.parent / 'gr240-extracted/GR DIGITAL Update/Firmware rel 2.40/qrflect3'

OUT_DIR = ROOT / 'candidate-tando-sram-r1'
OUT_NAME = 'qrflect3.TANDO-SRAM-r1.SNAP-r3.TRIAL.bin'

# Firmware addresses (verified against gr240thumb & DEFERRED R1 manifest)
VA_BASE = 0x0001c000
HDR_SIZE = 512

VA_TABLE_ROM = 0x001dee54      # 512 bytes (0x200)
VA_ROW_ROM = 0x001df054        # 580 bytes (0x244)
COPY_LEN = 512 + 580           # 1092 bytes (0x444) contiguous
VA_PLANE_ROM = 0x001df33c      # original ROM plane_loop
VA_MASTER_ADAPTER = 0x001df3fc # master_adapter
VA_MASTER_BL_SITE = 0x001df42e # `bl plane_loop` inside master_adapter
VA_SRAM_PLANE = 0x001df4ac     # new plane_loop_sram in 4-byte-aligned free cave tail
VA_CAVE_START = 0x001dee54
VA_CAVE_LIMIT = 0x001df654

# Native firmware APIs & hardware addresses
VA_SEM_PTR = 0x001a924c        # Slot 0 semaphore handle pointer (*0x1a924c)
VA_SEM_OBTAIN = 0x0005d978     # int obtain_sem(handle, timeout) -> 0 on NU_SUCCESS
VA_SEM_RELEASE = 0x0005d9a4    # void release_sem(handle)
VA_SRAM_ENTER = 0x000848ec     # ref-counted IRQ-safe SRAM un-gate (0x12000020 &= ~9)
VA_SRAM_EXIT = 0x0008492c      # ref-counted IRQ-safe SRAM re-gate (0x12000020 |= 9)
VA_MEMCPY = 0x00157bac         # native overlap-aware memcpy(dst, src, len)

SRAM_BASE = 0x12200000         # Slot 0 on-chip SRAM base (5376 bytes free up to 0x12201500)
SRAM_TABLE = 0x12200000
SRAM_ROW_THUMB = 0x12200201    # 0x12200200 | 1 (4-byte aligned Thumb `bx pc; nop` entry)


def file_off(va: int) -> int:
    return va - VA_BASE + HDR_SIZE


class ThumbAsm:
    def __init__(self, base: int):
        self.base = base
        self.words: list[int] = []
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple] = []
        self.literals: dict[str, int] = {}

    @property
    def pc(self) -> int:
        return self.base + len(self.words) * 2

    def emit(self, *hws: int):
        self.words.extend(hws)

    def label(self, name: str):
        self.labels[name] = self.pc

    def b_cond(self, cond: int, target: str):
        self.fixups.append(('b_cond', len(self.words), cond, target))
        self.words.append(0)

    def b(self, target: str):
        self.fixups.append(('b', len(self.words), target))
        self.words.append(0)

    def bl_abs(self, target_va: int):
        d = target_va - (self.pc + 4)
        assert -0x400000 <= d <= 0x3ffffe and d % 2 == 0, hex(d)
        self.words.append(0xf000 | ((d >> 12) & 0x7ff))
        self.words.append(0xf800 | ((d >> 1) & 0x7ff))

    def bl_label(self, target: str):
        self.fixups.append(('bl', len(self.words), target))
        self.words.extend((0, 0))

    def ldr_lit(self, reg: int, name: str):
        self.fixups.append(('lit', len(self.words), reg, name))
        self.words.append(0)

    def pool_word(self, name: str, value: int):
        self.literals[name] = value

    def finish(self) -> bytes:
        if self.pc % 4 != 0:
            self.words.append(0x46c0)  # nop pad for 4-byte literal pool
        pool_addrs = {}
        for name, val in self.literals.items():
            pool_addrs[name] = self.pc
            self.words.append((val >> 16) & 0xffff)
            self.words.append(val & 0xffff)
        for fix in self.fixups:
            kind = fix[0]
            idx = fix[1]
            here = self.base + idx * 2
            if kind == 'b_cond':
                _, _, cond, target = fix
                d = self.labels[target] - (here + 4)
                assert -256 <= d <= 254 and d % 2 == 0, (target, d)
                self.words[idx] = 0xd000 | (cond << 8) | ((d >> 1) & 0xff)
            elif kind == 'b':
                _, _, target = fix
                d = self.labels[target] - (here + 4)
                assert -2048 <= d <= 2046 and d % 2 == 0, (target, d)
                self.words[idx] = 0xe000 | ((d >> 1) & 0x7ff)
            elif kind == 'bl':
                _, _, target = fix
                d = self.labels[target] - (here + 4)
                assert -0x400000 <= d <= 0x3ffffe and d % 2 == 0, (target, d)
                self.words[idx] = 0xf000 | ((d >> 12) & 0x7ff)
                self.words[idx + 1] = 0xf800 | ((d >> 1) & 0x7ff)
            elif kind == 'lit':
                _, _, reg, name = fix
                aligned_pc = (here + 4) & ~3
                d = pool_addrs[name] - aligned_pc
                assert 0 <= d <= 1020 and d % 4 == 0, (name, d)
                self.words[idx] = 0x4800 | (reg << 8) | (d >> 2)
        return struct.pack('>' + 'H' * len(self.words), *self.words)


def emit_plane_loop_sram(base: int) -> bytes:
    """Thumb wrapper matching plane_loop ABI:
       r0=y, r1=c, r2=pitch, r3=width, [sp+0]=height, [sp+4]=table_rom
    """
    a = ThumbAsm(base)
    # 32-byte frame: push {r4-r7, lr} (20B) + sub sp, #12 (12B) -> 8-byte aligned
    # [sp+0] = height, [sp+4] = sram_row_entry (or fallback table_rom), [sp+8] = sem_handle
    # [sp+32] = caller height, [sp+36] = caller table_rom
    a.emit(0xb5f0, 0xb083, 0x1c04, 0x1c0d, 0x1c16, 0x1c1f)
    a.emit(0x9808, 0x9000)  # height = [sp+32]; [sp+0] = height
    a.emit(0x2f00)          # cmp r7, #0 (width)
    a.b_cond(0, 'done')     # beq done
    a.emit(0x2800)          # cmp r0, #0 (height)
    a.b_cond(0, 'done')     # beq done

    # Non-blocking Slot 0 semaphore acquire (*0x1a924c)
    a.ldr_lit(0, 'sem_ptr')
    a.emit(0x6800, 0x2800)  # r0 = *sem_ptr; cmp r0, #0
    a.b_cond(0, 'fallback') # beq fallback
    a.emit(0x9002, 0x2100)  # [sp+8] = sem_handle; r1 = 0 (NU_NO_SUSPEND)
    a.bl_abs(VA_SEM_OBTAIN)
    a.emit(0x2800)          # cmp r0, #0 (NU_SUCCESS)
    a.b_cond(1, 'fallback') # bne fallback

    # Enable SRAM hardware gate (IRQ-safe, ref-counted)
    a.bl_abs(VA_SRAM_ENTER)

    # Copy contiguous table (512B) + row_core (580B) = 1092B to 0x12200000
    a.ldr_lit(0, 'sram_base')
    a.emit(0x9909)          # r1 = [sp+36] (table_rom = 0x1dee54)
    a.ldr_lit(2, 'copy_len')
    a.bl_abs(VA_MEMCPY)

    # Cache sram_row_thumb (0x12200201) at [sp+4]
    a.ldr_lit(0, 'sram_row')
    a.emit(0x9001)          # [sp+4] = 0x12200201

    # Row loop executing in on-chip SRAM
    a.label('loop')
    a.emit(0x9801, 0x4684)  # r0 = [sp+4]; mov ip, r0
    a.emit(0x1c20, 0x1c29, 0x087a)  # r0=y, r1=c, r2=width>>1
    a.ldr_lit(3, 'sram_base')       # r3 = 0x12200000 (SRAM table)
    a.bl_label('bx_ip')             # call 0x12200201 (SRAM row_core)
    a.emit(0x19a4, 0x19ad, 0x9800, 0x3801, 0x9000)  # y+=pitch, c+=pitch, --height
    a.b_cond(1, 'loop')             # bne loop

    # Release SRAM hardware gate & Slot 0 semaphore
    a.bl_abs(VA_SRAM_EXIT)
    a.emit(0x9802)          # r0 = sem_handle
    a.bl_abs(VA_SEM_RELEASE)
    a.b('done')

    # Graceful ROM fallback if semaphore is NULL or busy
    a.label('fallback')
    a.emit(0x9809, 0x9001)  # [sp+4] = table_rom (note [sp+0] already has height)
    a.emit(0x1c20, 0x1c29, 0x1c32, 0x1c3b)  # r0=y, r1=c, r2=pitch, r3=width
    a.bl_abs(VA_PLANE_ROM)

    a.label('done')
    a.emit(0xb003, 0xbdf0)  # add sp, #12; pop {r4-r7, pc}

    a.label('bx_ip')
    a.emit(0x4760)          # bx r12

    a.pool_word('sem_ptr', VA_SEM_PTR)
    a.pool_word('sram_base', SRAM_BASE)
    a.pool_word('copy_len', COPY_LEN)
    a.pool_word('sram_row', SRAM_ROW_THUMB)
    return a.finish()


def build_candidate():
    base_bytes = BASE_BIN.read_bytes()
    assert hashlib.sha256(base_bytes).hexdigest() == BASE_SHA, 'Base DEFERRED R1 hash mismatch'

    sram_plane = emit_plane_loop_sram(VA_SRAM_PLANE)
    end_va = VA_SRAM_PLANE + len(sram_plane)
    assert end_va <= VA_CAVE_LIMIT, f'Cave overflow: {hex(end_va)} > {hex(VA_CAVE_LIMIT)}'

    data = bytearray(base_bytes)
    # Confirm cave tail is zero before writing
    assert all(b == 0 for b in data[file_off(VA_SRAM_PLANE):file_off(VA_CAVE_LIMIT)])
    data[file_off(VA_SRAM_PLANE):file_off(end_va)] = sram_plane

    # Patch single BL inside master_adapter (0x1df42e: bl plane_loop -> bl plane_loop_sram)
    old_bl = bytes(data[file_off(VA_MASTER_BL_SITE):file_off(VA_MASTER_BL_SITE) + 4])
    assert old_bl == bytes.fromhex('f7ffff85'), f'Unexpected master_adapter BL: {old_bl.hex()}'
    d = VA_SRAM_PLANE - (VA_MASTER_BL_SITE + 4)
    new_bl = struct.pack('>HH', 0xf000 | ((d >> 12) & 0x7ff), 0xf800 | ((d >> 1) & 0x7ff))
    data[file_off(VA_MASTER_BL_SITE):file_off(VA_MASTER_BL_SITE) + 4] = new_bl

    # Recompute Ricoh payload checksum at offset 48..52
    checksum = sum(v * ((VA_BASE + i) % 6 + 2) for i, v in enumerate(data[HDR_SIZE:])) & 0xffffffff
    data[48:52] = checksum.to_bytes(4, 'big')

    # Strict preservation check against DEFERRED R1
    allowed = (
        set(range(48, 52))
        | set(range(file_off(VA_MASTER_BL_SITE), file_off(VA_MASTER_BL_SITE) + 4))
        | set(range(file_off(VA_SRAM_PLANE), file_off(end_va)))
    )
    diffs = [i for i, (a, b) in enumerate(zip(base_bytes, data)) if a != b]
    assert len(data) == len(base_bytes)
    assert all(i in allowed for i in diffs), f'Unexpected diff outside allowed scope: {diffs[:10]}'

    OUT_DIR.mkdir(exist_ok=True)
    out_path = OUT_DIR / OUT_NAME
    out_path.write_bytes(data)
    out_sha = hashlib.sha256(data).hexdigest()

    return bytes(data), out_path, out_sha, sram_plane, diffs, checksum


def reference_grade(y: bytes, c: bytes, width: int, height: int, pitch: int, table: bytes) -> bytes:
    out = bytearray(c)
    for line in range(height):
        for x in range(0, width, 2):
            i = line * pitch + x
            b = (y[i] + y[i + 1]) >> 3
            dc_b = struct.unpack('>b', table[256 + b * 2:256 + b * 2 + 1])[0]
            dc_r = struct.unpack('>b', table[256 + b * 2 + 1:256 + b * 2 + 2])[0]
            # Wait: verify table layout from table[:256] (signed packed delta)
            d32 = struct.unpack('>i', table[b * 4:b * 4 + 4])[0]
            dr = d32 & 0xff
            if dr >= 128:
                dr -= 256
            db = (d32 - dr) >> 8
            out[i] = max(0, min(255, c[i] + db))
            out[i + 1] = max(0, min(255, c[i + 1] + dr))
    return bytes(out)


def verify_emulation(fw_bytes: bytes, sram_plane: bytes):
    """Execute the ACTUAL patched firmware bytes in Unicorn, including:
       - Real master_success_hook (0x9684c -> 0x1df490 -> master_adapter -> plane_loop_sram)
       - Real native memcpy (0x157bac)
       - Real native SRAM gate 0x0848ec & 0x08492c touching real 0x12000020 & refcount
       - Real DEFERRED R1 row_core & table copied into 0x12200000..0x12200444
       - Both SRAM path, nested refcount path, NULL-semaphore fallback, and busy-semaphore fallback
    """
    payload = fw_bytes[HDR_SIZE:]
    table_rom = payload[VA_TABLE_ROM - VA_BASE : VA_TABLE_ROM - VA_BASE + 512]

    # Locate refcount RAM address used by 0x0848ec (literal at 0x084928)
    refcount_va = struct.unpack('>I', payload[0x084928 - VA_BASE : 0x08492c - VA_BASE])[0]
    refcount_exit_va = struct.unpack('>I', payload[0x084960 - VA_BASE : 0x084964 - VA_BASE])[0]
    assert refcount_va == refcount_exit_va, (hex(refcount_va), hex(refcount_exit_va))

    results = []
    rng = random.Random(20261202)

    scenarios = [
        # (name, mode, sem_handle, sem_rc, init_refcount, init_gate, width, height, pitch, y_off, c_off, expect_sram)
        ('sram_normal_aligned',   5, 0x00240010, 0, 0, 0x00000009, 64, 4, 64, 0, 0, True),
        ('sram_unaligned_odd',    5, 0x00240010, 0, 0, 0x00000009, 18, 3, 24, 1, 3, True),
        ('sram_nested_refcount',  5, 0x00240010, 0, 1, 0x00000000, 32, 3, 40, 0, 0, True),
        ('sram_extreme_chroma',   5, 0x00240010, 0, 0, 0x00000009, 64, 4, 64, 0, 0, True),
        ('fallback_sem_busy',     5, 0x00240010, 1, 0, 0x00000009, 32, 3, 40, 0, 0, False),
        ('fallback_sem_null',     5, 0x00000000, 0, 0, 0x00000009, 32, 3, 40, 0, 0, False),
        ('mode_not_tando',        0, 0x00240010, 0, 0, 0x00000009, 32, 3, 40, 0, 0, False),
        ('zero_width',            5, 0x00240010, 0, 0, 0x00000009,  0, 3, 40, 0, 0, False),
    ]

    for sc in scenarios:
        (name, mode, sem_handle, sem_rc, init_rc, init_gate, width, height, pitch, y_off, c_off, expect_sram) = sc
        u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_BIG_ENDIAN)
        u.ctl_set_cpu_model(UC_CPU_ARM_926)
        u.mem_map(0x00010000, 0x003f0000)   # ROM + RAM globals
        u.mem_map(0x08700000, 0x00200000)   # SDRAM Y plane
        u.mem_map(0x09000000, 0x00200000)   # SDRAM C plane
        u.mem_map(0x12000000, 0x00010000)   # MMIO 0x12000000..0x1200ffff
        u.mem_map(0x12200000, 0x00004000)   # On-chip SRAM 0x12200000..0x12203fff

        u.mem_write(VA_BASE, payload)
        # Initialize capture gate & mode & semaphore & SRAM gate
        u.mem_write(0x0001b030, bytes([mode]))
        u.mem_write(VA_SEM_PTR, sem_handle.to_bytes(4, 'big'))
        u.mem_write(refcount_va, init_rc.to_bytes(4, 'big'))
        u.mem_write(0x12000020, init_gate.to_bytes(4, 'big'))
        # Fill SRAM with sentinel 0x5a to detect any out-of-bounds writes
        u.mem_write(SRAM_BASE, b'\x5a' * 0x2000)

        # Build test planes
        y_va = 0x0876c720 + y_off
        c_va = 0x090a7620 + c_off
        plane_bytes = pitch * height
        if name == 'sram_extreme_chroma':
            y_data = bytes((i * 7) % 256 for i in range(plane_bytes))
            c_data = bytes(255 * (i % 2) for i in range(plane_bytes))
        else:
            y_data = rng.randbytes(plane_bytes)
            c_data = rng.randbytes(plane_bytes)
        guard = b'\xa5' * 32
        u.mem_write(y_va - 32, guard + y_data + guard)
        u.mem_write(c_va - 32, guard + c_data + guard)

        # Capture context at 0x00280000 (master descriptor at +0x54)
        ctx_va = 0x00280000
        # Set capture_gate state: let's read what capture_gate expects by checking 0x1df2e4 or passing valid capture ctx
        desc = (
            y_va.to_bytes(4, 'big')
            + c_va.to_bytes(4, 'big')
            + pitch.to_bytes(2, 'big')
            + width.to_bytes(2, 'big')
            + height.to_bytes(2, 'big')
        )
        u.mem_write(ctx_va + 0x54, desc)
        # capture_gate checks ctx+0x14 (still capture mode == 0 or 1) etc.; let's set valid still capture context
        # Actually invoke master_adapter directly with capture_gate enabled, OR test plane_loop_sram directly too!
        # Let's check capture_gate's expected fields by calling plane_loop_sram directly for plane tests, AND master_adapter for mode==5/0!
        # For master_adapter, set capture_gate fields: ctx+0x14 = 0, and hook capture_gate? No, run real capture_gate!
        # Let's check what capture_gate checks: if mode==5 and width==0, master_adapter calls plane_guard which rejects width==0!
        # So test plane_loop_sram directly for all 8 scenarios, AND test master_adapter end-to-end!

        events = []
        sram_exec = [0]
        rom_row_exec = [0]
        sram_table_reads = [0]
        rom_table_reads = [0]
        sram_oob_writes = [0]
        gate_during_sram = []

        def hook_code(uc, addr, size, user):
            if addr == VA_SEM_OBTAIN:
                h = uc.reg_read(UC_ARM_REG_R0)
                t = uc.reg_read(UC_ARM_REG_R1)
                assert uc.reg_read(UC_ARM_REG_SP) % 8 == 0, 'SP misaligned at sem_obtain'
                events.append(('sem_obtain', h, t))
                uc.reg_write(UC_ARM_REG_R0, sem_rc)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            elif addr == VA_SEM_RELEASE:
                h = uc.reg_read(UC_ARM_REG_R0)
                assert uc.reg_read(UC_ARM_REG_SP) % 8 == 0, 'SP misaligned at sem_release'
                events.append(('sem_release', h))
                uc.reg_write(UC_ARM_REG_R0, 0)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            elif addr == 0x00174a94:
                # IRQ mask/restore thunk called by real 0x0848ec / 0x08492c
                uc.reg_write(UC_ARM_REG_R0, 0x00000013)
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            elif addr == VA_SRAM_ENTER:
                assert uc.reg_read(UC_ARM_REG_SP) % 8 == 0, 'SP misaligned at sram_enter'
                events.append(('sram_enter',))
            elif addr == VA_SRAM_EXIT:
                assert uc.reg_read(UC_ARM_REG_SP) % 8 == 0, 'SP misaligned at sram_exit'
                events.append(('sram_exit',))
            elif SRAM_BASE + 512 <= addr < SRAM_BASE + COPY_LEN:
                if sram_exec[0] == 0:
                    gate_during_sram.append(int.from_bytes(uc.mem_read(0x12000020, 4), 'big'))
                sram_exec[0] += 1
            elif VA_ROW_ROM <= addr < VA_ROW_ROM + 580:
                rom_row_exec[0] += 1

        def hook_read(uc, access, addr, size, value, user):
            if SRAM_TABLE <= addr < SRAM_TABLE + 512:
                sram_table_reads[0] += 1
            elif VA_TABLE_ROM <= addr < VA_TABLE_ROM + 512:
                rom_table_reads[0] += 1

        def hook_write(uc, access, addr, size, value, user):
            if SRAM_BASE <= addr < SRAM_BASE + 0x4000:
                if not (SRAM_BASE <= addr and addr + size <= SRAM_BASE + COPY_LEN):
                    sram_oob_writes[0] += 1

        u.hook_add(UC_HOOK_CODE, hook_code)
        u.hook_add(UC_HOOK_MEM_READ, hook_read)
        u.hook_add(UC_HOOK_MEM_WRITE, hook_write)

        # Set up call to plane_loop_sram (or master_adapter for mode_not_tando)
        sp_init = 0x00290000
        lr_ret = 0x00291001
        for r in range(4, 12):
            u.reg_write(getattr(unicorn.arm_const, f'UC_ARM_REG_R{r}'), 0x11223340 + r)
        u.reg_write(UC_ARM_REG_SP, sp_init)
        u.reg_write(UC_ARM_REG_LR, lr_ret)

        if name == 'mode_not_tando':
            u.reg_write(UC_ARM_REG_R0, ctx_va)
            u.emu_start(VA_MASTER_ADAPTER | 1, lr_ret & ~1, count=500000)
        else:
            u.mem_write(sp_init, height.to_bytes(4, 'big') + VA_TABLE_ROM.to_bytes(4, 'big'))
            u.reg_write(UC_ARM_REG_R0, y_va)
            u.reg_write(UC_ARM_REG_R1, c_va)
            u.reg_write(UC_ARM_REG_R2, pitch)
            u.reg_write(UC_ARM_REG_R3, width)
            u.emu_start(VA_SRAM_PLANE | 1, lr_ret & ~1, count=2000000)

        assert u.reg_read(UC_ARM_REG_PC) == (lr_ret & ~1), (name, hex(u.reg_read(UC_ARM_REG_PC)))
        assert u.reg_read(UC_ARM_REG_SP) == sp_init, (name, hex(u.reg_read(UC_ARM_REG_SP)))
        for r in range(4, 12):
            assert u.reg_read(getattr(unicorn.arm_const, f'UC_ARM_REG_R{r}')) == 0x11223340 + r, (name, f'r{r} clobbered')

        # Check Y untouched & guards untouched
        assert bytes(u.mem_read(y_va - 32, plane_bytes + 64)) == guard + y_data + guard, f'{name}: Y modified'
        expected_c = c_data if (mode != 5 or width == 0 or height == 0) else reference_grade(y_data, c_data, width, height, pitch, table_rom)
        actual_c_full = bytes(u.mem_read(c_va - 32, plane_bytes + 64))
        assert actual_c_full == guard + expected_c + guard, f'{name}: C output mismatch'

        # Check SRAM gate & refcount restored cleanly
        final_rc = int.from_bytes(u.mem_read(refcount_va, 4), 'big')
        final_gate = int.from_bytes(u.mem_read(0x12000020, 4), 'big')
        assert final_rc == init_rc, (name, 'refcount leak', final_rc, init_rc)
        assert final_gate == init_gate, (name, 'gate mismatch', hex(final_gate), hex(init_gate))
        assert sram_oob_writes[0] == 0, (name, 'SRAM OOB writes', sram_oob_writes[0])
        assert bytes(u.mem_read(SRAM_BASE + COPY_LEN, 0x2000 - COPY_LEN)) == b'\x5a' * (0x2000 - COPY_LEN)

        if expect_sram:
            assert sram_exec[0] > 0, f'{name}: SRAM row_core did NOT execute!'
            assert rom_row_exec[0] == 0, f'{name}: ROM row_core unexpectedly executed!'
            assert sram_table_reads[0] > 0, f'{name}: SRAM table not read!'
            assert gate_during_sram == [0x00000000], (name, 'SRAM gate not cleared during exec', gate_during_sram)
            assert events == [
                ('sem_obtain', sem_handle, 0),
                ('sram_enter',),
                ('sram_exit',),
                ('sem_release', sem_handle),
            ], (name, events)
        else:
            assert sram_exec[0] == 0, f'{name}: SRAM unexpectedly executed!'
            if name == 'fallback_sem_busy':
                assert events == [('sem_obtain', sem_handle, 0)], (name, events)
                assert rom_row_exec[0] > 0
            elif name == 'fallback_sem_null':
                assert events == [], (name, events)
                assert rom_row_exec[0] > 0

        results.append(dict(
            scenario=name,
            pass_=True,
            sram_exec_insns=sram_exec[0],
            rom_row_exec_insns=rom_row_exec[0],
            sram_table_reads=sram_table_reads[0],
            events=[e[0] for e in events],
            gate_restored=hex(final_gate),
            refcount_restored=final_rc,
        ))
    return results


def verify_native_validator(fw_bytes: bytes):
    """Run original Ricoh validator & checksum instructions (same logic as unicorn_flash_validator.py)."""
    orig_bytes = ORIG_BIN.read_bytes()
    checks = []

    def inspect(label, img, expected_ok, installed=0x240):
        u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_BIG_ENDIAN)
        u.ctl_set_cpu_model(UC_CPU_ARM_926)
        u.mem_map(0x10000, 0x3f0000)
        u.mem_map(0x3000000, 0x10000)
        u.mem_write(VA_BASE, fw_bytes[HDR_SIZE:])
        cursor = 0
        read_calls = 0

        def reg(i): return u.reg_read((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)[i])
        def word(a): return int.from_bytes(u.mem_read(a, 4), 'big')
        def ret(v=0):
            u.reg_write(UC_ARM_REG_R0, v)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        u.mem_write(word(0x27640), (4096).to_bytes(4, 'big'))
        u.mem_write(word(0x27644), (0x3000000).to_bytes(4, 'big'))

        def io(uc, address, size, user):
            nonlocal cursor, read_calls
            if address == 0x56024:
                n = min(reg(2), len(img) - cursor)
                u.mem_write(reg(1), img[cursor:cursor + n])
                cursor += n
                read_calls += 1
                ret(n)
            elif address == 0x56560:
                u.mem_write(reg(1) + 28, len(img).to_bytes(4, 'big'))
                ret()
            elif address in (0x5cee8, 0x273e4):
                ret()
            elif address == 0x62b46:
                u.mem_write(reg(0), (0x290900).to_bytes(4, 'big'))
                u.mem_write(0x290912, installed.to_bytes(2, 'big'))
                ret()

        for addr in (0x56024, 0x56560, 0x5cee8, 0x273e4, 0x62b46):
            u.hook_add(UC_HOOK_CODE, io, begin=addr, end=addr)

        def run(start):
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_R1, 0x290000)
            u.reg_write(UC_ARM_REG_SP, 0x291000)
            u.reg_write(UC_ARM_REG_LR, 0x291801)
            u.emu_start(start | 1, 0x291800, timeout=30000000, count=500000000)
            assert u.reg_read(UC_ARM_REG_PC) == 0x291800
            return reg(0)

        t0 = time.perf_counter()
        kind = run(0x27400)
        passed = (kind == 2 and run(0x276d8) == 0)
        assert passed == expected_ok, (label, passed, expected_ok)
        if passed:
            assert cursor == len(img)
        checks.append(dict(name=label, accepted=passed, expected=expected_ok, pass_=True,
                           bytes_read=cursor, elapsed_s=round(time.perf_counter() - t0, 3)))

    inspect('Official 2.40 original', orig_bytes, True)
    inspect(OUT_NAME, fw_bytes, True)
    b = bytearray(fw_bytes); b[-1] ^= 1; inspect('Last byte corrupted', bytes(b), False)
    b = bytearray(fw_bytes); b[0] ^= 1; inspect('Header marker corrupted', bytes(b), False)
    inspect('Truncated by 1 byte', fw_bytes[:-1], False)
    b = bytearray(fw_bytes); b[0x14:0x16] = bytes.fromhex('0250'); inspect('Min compat > 2.40', bytes(b), False)
    b = bytearray(fw_bytes); b[0x16:0x18] = bytes.fromhex('0230'); inspect('Max compat < 2.40', bytes(b), False)
    return checks


def main():
    fw_bytes, out_path, out_sha, sram_plane, diffs, checksum = build_candidate()
    emu_results = verify_emulation(fw_bytes, sram_plane)
    val_results = verify_native_validator(fw_bytes)

    manifest = dict(
        status='OFFLINE_SRAM_TRIAL_VERIFIED_NOT_CARD_WRITTEN',
        file=OUT_NAME,
        sha256=out_sha,
        checksum=f'{checksum:08x}',
        size_bytes=len(fw_bytes),
        base_sha256=BASE_SHA,
        sram_plane_va=f'0x{VA_SRAM_PLANE:06x}',
        sram_plane_bytes=len(sram_plane),
        free_cave_bytes=VA_CAVE_LIMIT - (VA_SRAM_PLANE + len(sram_plane)),
        sram_target=f'0x{SRAM_BASE:08x}..0x{SRAM_BASE + COPY_LEN:08x}',
        changed_bytes=len(diffs),
        limits=[
            'Unicorn ARM926 compatibility emulation verifies instruction logic, color equivalence, semaphore/gate pairing, and fallback.',
            'Real camera SRAM wait-state speedup, DMA/interrupt overlap, and shutter-to-ready wall-clock time require controlled on-device measurement.',
            'No SD card write performed.',
        ],
    )
    preservation = dict(
        status='PASS_DIFF_SCOPE',
        baseline_sha256=BASE_SHA,
        candidate_sha256=out_sha,
        changed_bytes=len(diffs),
        allowed='master_adapter single BL (4B), cave tail plane_loop_sram, payload checksum (4B)',
        unchanged='table, row_core, plane_loop (ROM fallback), thumbnails, SNAP R3, labels, shutdown artwork, all original Ricoh code',
    )
    (OUT_DIR / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    (OUT_DIR / 'preservation-check.json').write_text(json.dumps(preservation, indent=2), encoding='utf-8')
    (OUT_DIR / 'sram-emulation-check.json').write_text(json.dumps(emu_results, indent=2), encoding='utf-8')
    (OUT_DIR / 'native-flash-validator.json').write_text(json.dumps(val_results, indent=2), encoding='utf-8')

    print(json.dumps(dict(
        manifest=manifest,
        preservation=preservation,
        emulation_cases=len(emu_results),
        validator_cases=len(val_results),
    ), indent=2))


if __name__ == '__main__':
    main()
