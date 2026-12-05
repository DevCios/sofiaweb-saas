import asyncio

import pytest

from workers import runtime


@pytest.mark.parametrize("fails", [False, True])
def test_run_async_empties_pool_on_the_task_loop(monkeypatch, fails: bool) -> None:
    loops: dict[str, asyncio.AbstractEventLoop] = {}

    class _Engine:
        async def dispose(self) -> None:
            loops["dispose"] = asyncio.get_running_loop()

    monkeypatch.setattr(runtime, "engine", _Engine())

    async def _task() -> str:
        loops["task"] = asyncio.get_running_loop()
        if fails:
            raise RuntimeError("fallo de tarea")
        return "ok"

    if fails:
        with pytest.raises(RuntimeError):
            runtime.run_async(_task())
    else:
        assert runtime.run_async(_task()) == "ok"

    assert loops["dispose"] is loops["task"]
