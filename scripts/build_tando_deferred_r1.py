"""Package deferred coefficient loads with the existing verified placement builder."""
from pathlib import Path
root = Path(__file__).resolve().parent
source = (root / 'build_tando_unroll8_r1.py').read_text()
source = source.replace('packed_unroll8_check.py', 'deferred_coefficient_probe.py')
source = source.replace("source=old['source'].replace", "fast['report']=fast['check']()\nsource=old['source'].replace")
source = source.replace("fast['scope']['emit_row']", "fast['emit_row']")
needle = 'a=source.index("with contextlib.redirect_stdout(io.StringIO()):\\n    profile_record")'
assert needle in source
source = source.replace(needle, "source=source.replace(\"lambda a: packed_table\",\"lambda a: fast['table']\")\n" + needle)
needle = "a=test.index('    d=ys|')"
assert needle in source
source = source.replace(needle, "test=test.replace('0x1df154',hex(p['row']))\n" + needle)
source = source.replace('unroll8', 'deferred').replace('UNROLL8', 'DEFERRED')
exec(compile(source, '<deferred builder>', 'exec'), {'__file__': str(root / 'build_tando_unroll8_r1.py')})
