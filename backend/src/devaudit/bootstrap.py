from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

from .api.http import create_api
from .application.batches import Service
from .domain.safety import Sanitizer, digest
from .infrastructure.db import Store, migrate
from .infrastructure.local import LocalInputs
from .infrastructure.outbound import OpenAICompatAdapter
from .infrastructure.vault import Vault
from .infrastructure.workflow import Workflow


def service_for(root, database, schedule, threshold=2, *, initialize=True):
    cleaner = Sanitizer()
    inputs = LocalInputs(root, cleaner)
    root = inputs.root
    database = Path(database)
    if initialize:
        database.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        migrate(database)
        database.chmod(0o600)
    return Service(
        digest(str(root)),
        Store(database, cleaner),
        inputs,
        Vault(cleaner),
        cleaner,
        schedule or (lambda job, bid: job(bid)),
        OpenAICompatAdapter(),
        Workflow(database.with_name(database.name + ".checkpoints.sqlite")),
        threshold,
    )


def create_app(root, database, port, token, code, threshold=2):
    pool = ThreadPoolExecutor(max_workers=3)
    service = service_for(root, database, pool.submit, threshold)

    @asynccontextmanager
    async def lifespan(app):
        service.recover()
        try:
            yield
        finally:
            pool.shutdown(wait=True)

    return create_api(service, port, token, code, lifespan)
