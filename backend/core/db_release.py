"""Long waits without a database connection."""
from django.db import connection


def hand_back_connection() -> None:
    """Give this thread's connection back to the pool before waiting for an AI model or a file parser.

    A request keeps its connection until it ends. Sixteen people waiting for a model would otherwise take every connection of the
    process, and running interviews could not save anything. The next query takes a new one. Inside a transaction nothing happens.
    """
    if not connection.in_atomic_block:
        connection.close()
