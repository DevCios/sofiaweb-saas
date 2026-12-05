import asyncio
from collections.abc import Coroutine
from typing import Any, TypeVar

from app.db.session import engine

T = TypeVar("T")


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    """Runs a task coroutine on its own event loop.

    Pooled asyncpg connections are bound to the loop that opened them, so the pool
    is emptied before that loop closes; otherwise the next task would reuse them.
    """

    async def _main() -> T:
        try:
            return await coro
        finally:
            await engine.dispose()

    return asyncio.run(_main())
