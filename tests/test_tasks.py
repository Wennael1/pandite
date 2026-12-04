"""Sous-tâches : annulation garantie et exceptions visibles (hors ligne)."""
import asyncio

from app.core import investigation as inv
from app.core.inputs import parse_input
from app.core.models import InputType, Pivot, Result
from app.core.registry import ModuleSpec
from app.core.tasks import run_bounded


def test_pending_subtasks_cancelled_and_errors_kept():
    async def go():
        before = len(asyncio.all_tasks())

        async def boom():
            raise ValueError("cassé")

        coros = {i: asyncio.sleep(10) for i in range(20)}
        coros["ok"] = asyncio.sleep(0, result="fini")
        coros["boom"] = boom()
        out = {o.key: o for o in await run_bounded(coros, 0.2)}
        await asyncio.sleep(0.2)
        return before, len(asyncio.all_tasks()), out

    before, after, out = asyncio.run(go())
    assert after == before  # aucune sous-tâche ne survit
    assert out["ok"].value == "fini"
    assert isinstance(out["boom"].error, ValueError)
    assert sum(o.timed_out for o in out.values()) == 20


def test_cancelling_the_module_cancels_subtasks():
    async def module():
        await run_bounded({i: asyncio.sleep(10) for i in range(20)}, 30)

    async def go():
        before = len(asyncio.all_tasks())
        t = asyncio.ensure_future(module())
        await asyncio.sleep(0.1)
        t.cancel()  # délai du runner / navigateur fermé
        await asyncio.gather(t, return_exceptions=True)
        await asyncio.sleep(0.2)
        return before, len(asyncio.all_tasks())

    before, after = asyncio.run(go())
    assert after == before


def test_failing_pivot_reported():
    async def email_mod(q, client):
        return [Result(module="fake_email", platform="S", exists=True, data={},
                       pivots=[Pivot(type=InputType.USERNAME, value="pseudo1", source="t")])]

    async def user_mod(q, client):
        raise RuntimeError("relance cassée")

    async def go():
        orig = inv.iter_modules
        email_spec = ModuleSpec("fake_email", frozenset({InputType.EMAIL}), email_mod)
        user_spec = ModuleSpec("fake_user", frozenset({InputType.USERNAME}), user_mod)
        inv_modules_for = inv.modules_for
        inv.modules_for = lambda t, only=None: [user_spec] if t is InputType.USERNAME else []

        async def failing_iter(q, specs, client):  # le runner lui-même échoue pendant la relance
            if q.type is InputType.USERNAME:
                raise RuntimeError("relance cassée")
            async for x in orig(q, specs, client):
                yield x
        inv.iter_modules = failing_iter
        try:
            return [ev async for ev in inv.investigate(parse_input("x1@nowhere.invalid"), [email_spec], None)]
        finally:
            inv.iter_modules, inv.modules_for = orig, inv_modules_for

    events = asyncio.run(go())
    final = events[-1].payload["pivots"]
    assert final[0]["value"] == "pseudo1" and final[0]["status"] == "error" and "relance cassée" in final[0]["error"]
