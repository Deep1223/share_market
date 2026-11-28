"""Create and restore-check one automatic-paper DB snapshot; never restore live data."""
import json
import sqlite3
import sys
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import MARKET_DIR, BACKUP_DIR
from app import local_backup, recovery


def main():
    source=MARKET_DIR/'auto_trader.db'
    if not source.is_file():raise SystemExit('No automatic-paper database exists yet.')
    destination=BACKUP_DIR/'auto-trader'
    destination.mkdir(parents=True,exist_ok=True)
    at=datetime.now(timezone.utc)
    archive=destination/f"auto-trader-{at.strftime('%Y%m%dT%H%M%S%fZ')}.zip"
    with tempfile.TemporaryDirectory(prefix='verify-',dir=destination) as folder:
        snapshot=Path(folder)/source.name
        record=local_backup._snapshot(source,snapshot)
        with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as packed:
            packed.write(snapshot,source.name)
            packed.writestr('manifest.json',json.dumps({'format':2,'scope':'automatic-paper database only',
                'created_at':at.isoformat(),'databases':[record],'artifacts':[]}))
        drill=recovery.drill(archive,scratch_parent=folder)
        restored=Path(folder)/'restored'
        recovery.restore(archive,restored)
        with closing(sqlite3.connect(restored/source.name)) as conn:
            state=conn.execute('SELECT data FROM auto_sessions ORDER BY created_at DESC LIMIT 1').fetchone()
            state=json.loads(state[0]).get('state') if state else 'no_session'
        report={'archive':str(archive),'bytes':archive.stat().st_size,'snapshot_sha256':record['sha256'],
                'verified':drill['ok'],'tables':record['tables'],'restored_latest_session_state':state}
    print(json.dumps(report))


if __name__=='__main__':main()
