"""Individual subtitle preparation pipeline steps and their registry."""

from collections.abc import Callable
from typing import TypeVar

from ..subtitle_context import Context

Step = Callable[[Context], None]
_StepFunction = TypeVar("_StepFunction", bound=Step)
STEP_REGISTRY: dict[str, tuple[Step, tuple[str, ...]]] = {}


def step(*, depends_on: tuple[str, ...] = ()):
    """Register a pipeline step and the names of its prerequisite steps."""

    def decorate(function: _StepFunction) -> _StepFunction:
        name = function.__name__
        if name in STEP_REGISTRY:
            raise ValueError(f"Duplicate pipeline step name: {name}")
        STEP_REGISTRY[name] = (function, depends_on)
        return function

    return decorate
