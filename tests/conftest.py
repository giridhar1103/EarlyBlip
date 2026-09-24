import os
import subprocess
from pathlib import Path

import pytest

TEST_DSN = 'dbname=earlyblip_test host=/var/run/postgresql'
os.environ['EARLYBLIP_DATABASE_URL'] = TEST_DSN
SCHEMA = [p for p in sorted((Path(__file__).parents[1] / 'sql').glob('*.sql')) if not any(x in p.name for x in ('roles', 'grants'))]


@pytest.fixture()
def db(tmp_path, monkeypatch):
    from earlyblip import config
    from earlyblip.db import connect
    monkeypatch.setattr(config, 'BRONZE_DIR', tmp_path / 'bronze')
    with connect() as conn:
        conn.execute('DROP SCHEMA IF EXISTS ops, silver, gold CASCADE')
    for path in SCHEMA:
        subprocess.run(['psql', '-q', '-v', 'ON_ERROR_STOP=1', TEST_DSN], stdin=path.open(), check=True,
                       capture_output=True)
    yield connect
