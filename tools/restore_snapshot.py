"""Restore a verified teaching snapshot to an EMPTY local cpw_app only."""
from pathlib import Path
import subprocess as sp
import hashlib, shutil, json, gzip, sys

BASE=Path(__file__).resolve().parents[1]
LATEST = __name__ == '__main__' and '--latest' in sys.argv[1:]
SNAP = BASE / ('delivery/results/cpw_app_20261230.sql.gz' if LATEST else 'delivery/results/cpw_app.sql.gz')
INFO = json.loads((BASE / ('delivery/results-20261230.json' if LATEST else 'delivery/results.json')).read_text(encoding='utf8'))
CMD=['docker','exec','-i','cpw-mysql','sh','-c',
     'export MYSQL_PWD="$(cat /run/secrets/cpw_app_password)" && exec mysql --protocol=tcp -h127.0.0.1 -ucpw_app_user --default-character-set=utf8mb4 -N -B cpw_app']

def query(sql):
    return sp.check_output(CMD,input=sql.encode('utf8')).decode('utf8').strip()

def main():
    args = [arg for arg in sys.argv[1:] if arg != '--latest']
    if args not in ([],['--import-empty']) or sys.argv.count('--latest') > 1:
        raise SystemExit('Usage: python tools/restore_snapshot.py [--latest] [--import-empty]')
    h=hashlib.sha256()
    with SNAP.open('rb') as f:
        for b in iter(lambda:f.read(2**20),b''):
            h.update(b)
    if h.hexdigest()!=INFO['sha256']:
        raise SystemExit('Snapshot SHA-256 mismatch. Run git lfs pull.')
    existing=query("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()")
    print(SNAP.name, 'verified. Objects already in cpw_app:',existing)
    if not args:
        return
    if existing!='0':
        raise SystemExit('Refusing import: cpw_app must be empty.')
    with gzip.open(SNAP,'rb') as f, sp.Popen(CMD,stdin=sp.PIPE) as proc:
        with proc.stdin:
            shutil.copyfileobj(f,proc.stdin,2**20)
        if proc.wait():
            raise SystemExit('Import failed. Inspect partial tables before doing anything else.')
    for script in ('schema.sql','rules.sql'):
        sp.run(CMD,input=(BASE/'implementation/data-platform/flink'/script).read_bytes(),check=True)
    for table,expected in INFO['tables'].items():
        if not table.replace('_','').isalnum():
            raise ValueError(table)
        actual=int(query('SELECT COUNT(*) FROM '+table))
        if actual!=expected:
            raise RuntimeError((table,actual,expected))
    print('18 table counts match. This is a static snapshot, not a running Flink job.')

if __name__=='__main__':
    main()