"""Safely patch a single legacy Taker insert with dialect-aware ON CONFLICT."""
import ast
from pathlib import Path

path = Path('src/infinity_grid/infrastructure/trailing_taker_reservation.py')
if not path.is_file():
    raise SystemExit('ABBRUCH: Zieldatei fehlt.')
raw = path.read_bytes()
text = raw.decode('utf-8')
if 'on_conflict_do_nothing' in text:
    raise SystemExit('ABBRUCH: Atomarer Insert bereits vorhanden.')
lines = text.splitlines(keepends=True)
insert_text = 'conn.execute(self.table.insert().values(**values))'
return_text = 'return True, self.get(*key)'
positions = [i for i, line in enumerate(lines) if line.strip() == insert_text]
if len(positions) != 1:
    raise SystemExit('ABBRUCH: Insert nicht eindeutig gefunden.')
i = positions[0]
j = i + 1
while j < len(lines) and not lines[j].strip():
    j += 1
if j >= len(lines) or lines[j].strip() != return_text:
    raise SystemExit('ABBRUCH: Erwarteter Rueckgabeblock fehlt.')
indent = lines[i][:len(lines[i]) - len(lines[i].lstrip(' \t'))]
return_indent = lines[j][:len(lines[j]) - len(lines[j].lstrip(' \t'))]
if '\t' in indent or '\t' in return_indent or len(indent) <= len(return_indent):
    raise SystemExit('ABBRUCH: Unerwartete Einrueckung.')
newline = '\r\n' if b'\r\n' in raw else '\n'
block = [
    'dialect = conn.dialect.name',
    'if dialect == "postgresql":',
    '    from sqlalchemy.dialects.postgresql import insert',
    'elif dialect == "sqlite":',
    '    from sqlalchemy.dialects.sqlite import insert',
    'else:',
    '    raise RuntimeError(f"Unsupported database dialect: {dialect}")',
    'statement = insert(self.table).values(**values).on_conflict_do_nothing(',
    '    index_elements=["userref", "symbol", "buy_txid"],',
    ')',
    'created = conn.execute(statement).rowcount == 1',
]
# Render relative indentation based on the actual source line.
rendered = []
for entry in block:
    spaces = len(entry) - len(entry.lstrip(' '))
    rendered.append(indent + (' ' * spaces) + entry.lstrip(' ') + newline)
post = [
    'saved = self.get(*key)',
    'if saved is None:',
    '    raise RuntimeError("Reservation state unknown: no dispatch permitted")',
    'if not created and (',
    '    saved["maker_client_id"] != values["maker_client_id"]',
    '    or saved["maker_txid"] != values["maker_txid"]',
    '    or saved["volume"] != values["volume"]',
    '):',
    '    raise ValueError("Conflicting existing Taker reservation")',
    'return created, saved',
]
for entry in post:
    spaces = len(entry) - len(entry.lstrip(' '))
    rendered.append(return_indent + (' ' * spaces) + entry.lstrip(' ') + newline)
updated = ''.join(lines[:i] + rendered + lines[j+1:])
ast.parse(updated)
backup = path.with_name(path.name + '.before_atomic_v2.bak')
if backup.exists():
    raise SystemExit('ABBRUCH: Sicherung existiert bereits.')
backup.write_bytes(raw)
path.write_bytes(updated.encode('utf-8'))
print('PATCH OK:', path)
print('BACKUP:', backup)
