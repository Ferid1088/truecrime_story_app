import asyncio
from types import SimpleNamespace

from app.documentary.detective import toolkit as TK
from app.documentary.detective.build_lock import graph_build_lock


def test_the_toolkit_stages_of_one_blueprint_never_overlap_and_the_later_one_reuses_the_graph(db_session, monkeypatch):
    active, peak, built = [], [], []

    def ensure(db, case, blueprint):
        if not built:
            built.append(blueprint.id)
        return SimpleNamespace(id=491, fresh=len(built) == 1)

    async def invoke(db, case, blueprint, graph):
        active.append(1)
        peak.append(len(active))
        await asyncio.sleep(0.05)
        active.pop()
        return "cards"

    monkeypatch.setattr(TK, "ensure_graph", ensure)
    monkeypatch.setattr(TK, "invoke", invoke)

    async def run():
        blueprint = SimpleNamespace(id=506)
        return await asyncio.gather(*(TK.stage_toolkit(db_session, None, blueprint) for _ in range(5)))

    results = asyncio.run(run())
    assert max(peak) == 1 and len(peak) == 5 and all(r[1] == "cards" for r in results)


def test_different_blueprints_do_not_wait_for_each_other(db_session):
    order = []

    async def hold(blueprint, pause):
        async with graph_build_lock(db_session, blueprint):
            order.append(("in", blueprint))
            await asyncio.sleep(pause)
            order.append(("out", blueprint))

    async def run():
        await asyncio.gather(hold(1, 0.1), hold(2, 0.01))

    asyncio.run(run())
    assert order.index(("out", 2)) < order.index(("out", 1))


def test_the_lock_is_released_when_the_build_fails(db_session):
    async def run():
        try:
            async with graph_build_lock(db_session, 7):
                raise RuntimeError("build failed")
        except RuntimeError:
            pass
        async with graph_build_lock(db_session, 7):
            return "second builder ran"

    assert asyncio.run(run()) == "second builder ran"
