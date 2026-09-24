import os
from datetime import timedelta
from pathlib import Path

DATA_DIR = Path(os.environ.get('EARLYBLIP_DATA_DIR', '/var/lib/earlyblip'))
BRONZE_DIR = DATA_DIR / 'bronze'
MODEL_DIR = Path(os.environ.get('EARLYBLIP_MODEL_DIR', DATA_DIR / 'models'))
ARTIFACT_DIR = DATA_DIR / 'artifacts'

BACKFILL = timedelta(days=int(os.environ.get('EARLYBLIP_BACKFILL_DAYS', '183')))

WINDOW = {'hn': timedelta(hours=1), 'gdelt': timedelta(minutes=15)}
# How long after a window closes before upstream is expected to have it.
READY_AFTER = {'hn': timedelta(minutes=10), 'gdelt': timedelta(minutes=20)}
# After this, a window upstream still does not serve is recorded as missing, not retried forever.
MISSING_AFTER = timedelta(hours=6)
# HN points and comment counts keep moving; windows this recent get one settled re-fetch.
SETTLE_AFTER = timedelta(hours=48)

MAX_ATTEMPTS = 8
LEASE = timedelta(minutes=15)
USER_AGENT = 'EarlyBlip/1.0 (+https://giriworks.com/earlyblip/)'
