"""Safe SD card write for T&O SRAM R1: hash check -> backup -> write qrflect3 only -> fsync -> readback -> receipt."""
from datetime import datetime
from pathlib import Path
import hashlib
import json
import os
import sys

ROOT = Path(__file__).resolve().parent
CAND_DIR = ROOT / 'candidate-tando-sram-r1'
SRC = CAND_DIR / 'qrflect3.TANDO-SRAM-r1.SNAP-r3.TRIAL.bin'

EXPECTED_SRC_SHA = 'e6e68b07af6d0deecf456f27355bf7da15905495c30030f0846519d6b83a0db8'
EXPECTED_CARD_Q3_SHA = 'eaeec26b1b65dcbc4c2e41ef25ddce27e651b8e20fdcf031206dfcf4c6f7bfd2'
EXPECTED_CARD_Q7_SHA = '1dd1a9d9cb2d5a8386b059722c01ac025f10dbe5f507c7cdb9f5d486f9c21c3f'

drive = Path(sys.argv[1] if len(sys.argv) > 1 else 'F:\\')
card_q3 = drive / 'qrflect3'
card_q7 = drive / 'qrflect7'


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def main():
    src_bytes = SRC.read_bytes()
    src_sha = sha256_bytes(src_bytes)
    assert len(src_bytes) == 2202472 and src_sha == EXPECTED_SRC_SHA, (len(src_bytes), src_sha)

    old_q3 = card_q3.read_bytes()
    old_q3_sha = sha256_bytes(old_q3)
    assert old_q3_sha == EXPECTED_CARD_Q3_SHA, f'Unexpected card qrflect3: {old_q3_sha}'

    old_q7 = card_q7.read_bytes()
    old_q7_sha = sha256_bytes(old_q7)
    assert old_q7_sha == EXPECTED_CARD_Q7_SHA, f'Unexpected card qrflect7: {old_q7_sha}'

    ts = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup_dir = CAND_DIR / f'card-backup-{ts}'
    backup_dir.mkdir(parents=True, exist_ok=False)
    (backup_dir / 'qrflect3').write_bytes(old_q3)
    (backup_dir / 'qrflect7').write_bytes(old_q7)
    assert sha256_bytes((backup_dir / 'qrflect3').read_bytes()) == old_q3_sha
    assert sha256_bytes((backup_dir / 'qrflect7').read_bytes()) == old_q7_sha

    # Write ONLY qrflect3 with flush + fsync
    with open(card_q3, 'wb') as f:
        f.write(src_bytes)
        f.flush()
        os.fsync(f.fileno())

    # Readback verification
    rb_q3 = card_q3.read_bytes()
    rb_q3_sha = sha256_bytes(rb_q3)
    rb_q7 = card_q7.read_bytes()
    rb_q7_sha = sha256_bytes(rb_q7)
    assert len(rb_q3) == len(src_bytes) and rb_q3_sha == EXPECTED_SRC_SHA, (len(rb_q3), rb_q3_sha)
    assert rb_q7_sha == EXPECTED_CARD_Q7_SHA, rb_q7_sha

    receipt = dict(
        status='CARD_READBACK_VERIFIED_NOT_CAMERA_FLASHED',
        timestamp=datetime.now().isoformat(timespec='seconds'),
        target=str(card_q3),
        source_file=str(SRC),
        source_sha256=src_sha,
        previous_qrflect3_sha256=old_q3_sha,
        readback_qrflect3_sha256=rb_q3_sha,
        readback_qrflect3_bytes=len(rb_q3),
        qrflect7_sha256=rb_q7_sha,
        qrflect7_unchanged=True,
        backup_dir=str(backup_dir),
    )
    receipt_path = CAND_DIR / f'card-write-{ts}.json'
    receipt_path.write_text(json.dumps(receipt, indent=2), encoding='utf-8')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
