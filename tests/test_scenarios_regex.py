"""Every plumbing scenario (not the language ones), end to end through the webhook app and the fake Chatwoot, with the keyword brain."""

import pytest

from cwbot.brain import RegexBrain
from sim.scenarios import SCENARIOS, run_scenario

PLUMBING = [s for s in SCENARIOS if not s.get("language")]


@pytest.mark.parametrize("sc", PLUMBING, ids=[s["id"] for s in PLUMBING])
async def test_scenario(sc):
    r = await run_scenario(sc, RegexBrain())
    assert r.passed, r.problems
