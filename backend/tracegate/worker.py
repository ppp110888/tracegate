"""Queue worker: claim queued gate runs and execute them."""
from __future__ import annotations

import argparse
import time
import uuid

from .config import Settings
from .db import claim_next_run, init_db, make_engine, make_sessionmaker
from .service import execute_run


def process_one(session_factory, settings: Settings, worker_id: str) -> bool:
    session = session_factory()
    try:
        run = claim_next_run(session, worker_id)
        if run is None:
            return False
        print(f"[tracegate] run {run.id} claimed by {worker_id}", flush=True)
        execute_run(session, run, settings)
        print(f"[tracegate] run {run.id} -> {run.status}/{run.decision}", flush=True)
        return True
    finally:
        session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Drain the queue and exit.")
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument("--worker-id", default=f"worker-{uuid.uuid4().hex[:8]}")
    options = parser.parse_args()
    settings = Settings.from_env()
    engine = make_engine(settings.database_url)
    init_db(engine)
    factory = make_sessionmaker(engine)
    if options.once:
        while process_one(factory, settings, options.worker_id):
            pass
        return
    while True:
        if not process_one(factory, settings, options.worker_id):
            time.sleep(options.interval)


if __name__ == "__main__":
    main()
