# v0.4.0
# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }

import genlayer as gl
from genlayer.types import u256


class Heartbeat(gl.contract.Contract):
    """Liveness probe: one counter that only moves forward by one."""

    counter: u256

    def __init__(self):
        self.counter = u256(0)

    @gl.public.view
    def get_counter(self) -> int:
        return int(self.counter)

    @gl.public.write
    def beat(self, value: u256) -> None:
        # Deterministic on purpose: no LLM or web call, so every validator agrees.
        current = int(self.counter)
        if int(value) != current + 1:
            raise gl.vm.UserError(
                f"[EXPECTED] beat {int(value)} does not follow counter {current}"
            )
        self.counter = u256(current + 1)
