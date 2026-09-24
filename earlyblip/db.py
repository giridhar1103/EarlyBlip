import os
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row


@contextmanager
def connect():
    # Local peer authentication: the service's Unix identity selects its DB role.
    dsn = os.environ.get("EARLYBLIP_DATABASE_URL", "dbname=earlyblip host=/var/run/postgresql")
    with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5, options='-c TimeZone=UTC') as connection:
        yield connection
