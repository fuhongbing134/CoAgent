"""Adapt low-level scheduler fixtures to the Web server's physical database binding."""

from contextlib import closing
import sqlite3

import web_chat as web
from workbench.collaboration.attempt_identity import database_identity
from workbench.workers.dispatch import cancel_collaboration


def bound_cancellation(path):
    # The standalone scheduler allows synthetic job IDs, unlike HTTP admission.
    # Bind only its cancellation callback, without changing the server's globals.
    with closing(sqlite3.connect(path)) as db:
        identity = database_identity(db)
    if not identity:
        raise AssertionError('Temporary database identity required')

    def cancel(job_id):
        return cancel_collaboration(job_id, service_identity=identity,
                                    ACTIVE_RUNS=web.ACTIVE_RUNS, ACTIVE_RUNS_LOCK=web.ACTIVE_RUNS_LOCK,
                                    connect_workbench=web.connect_workbench)

    return cancel
