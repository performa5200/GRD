"""Run original validator and checksum instructions; only filesystem/device providers are modelled."""
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'tools/python-arm-emulation'))
import unicorn
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_BIG_ENDIAN,UC_HOOK_CODE
from unicorn.arm_const import *

candidate=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'candidate-daido6-v240-r3/qrflect3.DAIDO6-2.40-r3.experimental.bin'
original=ROOT.parent/'gr240-extracted/GR DIGITAL Update/Firmware rel 2.40/qrflect3'
code=candidate.read_bytes()
assert hashlib.sha256(code).hexdigest() in ('12a126aa127410dd988d4b82fac4c09abab3bc873190a45eaaa625b6f808c112','4f46f44dcf694ab4412422b876012eb3c8687564d26f2b226a4002d60b10bcec','7fa28cb2c012c1df21ed1313cecf1d60bc5eacf2510410b615448fb89094415b','f87823b74ac9b8a33b7ad593e162fddc3ab273827809546d6e0bc171bc9d16db','f77501c173659554c62889c39a08ea0377614a0ca2a19177be33892840af6057','402ad0a5d12c9bb3b710ef53a367bb04c7f45073dd51646b4f144997ae920421','2fcf3937d6d974853e72210d2d7ed5fc345ff24d1d91ff13d8618a429a5fb748','6f81fe02aabdd0b9c1e260c8cc14b17f4acbb31fe03e6bec7f149b0915e3c6f9','3f79b9bf65218c187106b06579b7cb9b23ecc3125b2bd6d0e9e03f3bbca60c94','b12710bef09dae4846964e5786d14dc1eaa115c1a00e6aeb030a98e97d58f340','eaeb27961e7daca205fcd7a22a0a060e8b737d21a4bfa29d6629bc6ca12fb459','2bad33807d884581e4720635b3ea26ff6b2632860d7d8ce4444a2f80f1d9864a','d42dd27b6068a5a329177ccdb3d41b5a05b50494805241ddb920b0517f80fbe3','7cbfc7a0b38269dba9b7677811d4f16fc8d5df5ddf3de746bd3132c7e2bd90f4','701d1ebe93f09111895fc0c920629469c106474b0e73bf1759698def8964cd2e','cfd488b61a7023f39960be537c716d6b506e83855eb88c0beca3c59ba4c6af3a','401501c54de2b5cf44c8e71e655643a65b1da3d3a470e68e8fdf3a7ddea11635','43829bc8c132725aa2d43f0b6428797207e83b09da43801589a49b61e61d6d7e','13167751dceb9c5a14ef4551ba4d1b77147df0def040a800d8b3fe4eab13c887','4cea4d4ce0c60f12832c79a6e33ccfbcabe1064c371781d220f476ee21ea0236')
result={'engine':f'Unicorn {unicorn.__version__}', 'cpu':'ARM926 compatibility model',
        'candidate_sha256':hashlib.sha256(code).hexdigest(),'checks':[],
        'limits':['Native original validator, checksum and arithmetic/memory helpers execute, including real BL/BX.',
                  'Filesystem reads/stat, cancellation and current-version providers are modelled.',
                  'No SD driver, flash erase/program, full camera boot, device timing, or recovery validation.']}

def inspect(label,data,accepted,installed=0x240):
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_BIG_ENDIAN);u.ctl_set_cpu_model(UC_CPU_ARM_926)
    u.mem_map(0x10000,0x3f0000);u.mem_map(0x3000000,0x10000);u.mem_write(0x1c000,code[512:])
    cursor=0;read_calls=0
    def reg(index):return u.reg_read((UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)[index])
    def word(a):return int.from_bytes(u.mem_read(a,4),'big')
    def ret(value=0):u.reg_write(UC_ARM_REG_R0,value);u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))
    # These runtime variables hold the read chunk size and buffer used by 0x275cc.
    u.mem_write(word(0x27640),(4096).to_bytes(4,'big'))
    u.mem_write(word(0x27644),(0x3000000).to_bytes(4,'big'))
    def io(uc,address,size,user):
        nonlocal cursor,read_calls
        if address==0x56024:
            n=min(reg(2),len(data)-cursor);u.mem_write(reg(1),data[cursor:cursor+n]);cursor+=n;read_calls+=1;ret(n)
        elif address==0x56560:u.mem_write(reg(1)+28,len(data).to_bytes(4,'big'));ret()
        elif address in (0x5cee8,0x273e4):ret()
        elif address==0x62b46:
            u.mem_write(reg(0),(0x290900).to_bytes(4,'big'));u.mem_write(0x290912,installed.to_bytes(2,'big'));ret()
        else:raise AssertionError(hex(address))
    for address in (0x56024,0x56560,0x5cee8,0x273e4,0x62b46):u.hook_add(UC_HOOK_CODE,io,begin=address,end=address)
    def run(start):
        u.reg_write(UC_ARM_REG_R0,1);u.reg_write(UC_ARM_REG_R1,0x290000)
        u.reg_write(UC_ARM_REG_SP,0x291000);u.reg_write(UC_ARM_REG_LR,0x291801)
        u.emu_start(start|1,0x291800,timeout=30000000,count=500000000)
        assert u.reg_read(UC_ARM_REG_PC)==0x291800,(label,'timeout/budget',hex(u.reg_read(UC_ARM_REG_PC)),cursor)
        return reg(0)
    before=time.perf_counter();kind=run(0x27400)
    passed=kind==2 and run(0x276d8)==0
    assert passed==accepted,(label,passed,accepted)
    if passed:assert cursor==len(data)
    record={'name':label,'accepted':passed,'expected':accepted,'pass':True,'read_calls':read_calls,
            'bytes_read':cursor,'elapsed_seconds':round(time.perf_counter()-before,3)}
    result['checks'].append(record);print(json.dumps(record),flush=True)

try:
    inspect('Official original',original.read_bytes(),True)
    inspect(candidate.name+' with actual full-payload checksum function',code,True)
    broken=bytearray(code);broken[-1]^=1;inspect('Last payload byte corrupted; actual checksum rejects',bytes(broken),False)
    broken=bytearray(code);broken[0]^=1;inspect('Corrupted marker',bytes(broken),False)
    inspect('Truncated file',code[:-1],False)
    broken=bytearray(code);broken[0x14:0x16]=bytes.fromhex('0250');inspect('Minimum compatibility above photographed CPU2 2.40',bytes(broken),False)
    broken=bytearray(code);broken[0x16:0x18]=bytes.fromhex('0230');inspect('Maximum compatibility below photographed CPU2 2.40',bytes(broken),False)
    result['status']='PASS_NATIVE_VALIDATOR_AND_CHECKSUM_FILESYSTEM_MODELLED_NOT_DEVICE_ACCEPTANCE'
except Exception as error:
    result['status']='FAIL';result['error']=repr(error);raise
finally:
    (candidate.parent/'native-flash-validator.json' if len(sys.argv)>1 else ROOT/'unicorn-flash-validator-r3.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
