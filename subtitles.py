"""Run the subtitle preparation pipeline."""

from __future__ import annotations

import logging
from graphlib import TopologicalSorter
from importlib import import_module
from pkgutil import iter_modules

from . import steps
from .steps import STEP_REGISTRY
from .subtitle_context import Context


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def run_pipeline(context: Context) -> Context:
    """Discover registered steps, order them by dependency, and run them."""

    for module in iter_modules(steps.__path__, f"{steps.__name__}."):
        import_module(module.name)

    for name, (_, dependencies) in STEP_REGISTRY.items():
        unknown = set(dependencies) - STEP_REGISTRY.keys()
        if unknown:
            raise ValueError(
                f"Step {name!r} depends on unknown step(s): {', '.join(sorted(unknown))}"
            )

    dependency_graph = {
        name: dependencies for name, (_, dependencies) in STEP_REGISTRY.items()
    }
    ordered_names = tuple(TopologicalSorter(dependency_graph).static_order())
    total_steps = len(ordered_names)
    for step_number, name in enumerate(ordered_names, start=1):
        print(f"[Step {step_number} of {total_steps}]: {name}")
        STEP_REGISTRY[name][0](context)
        print("")
    return context


def main() -> None:
    context = run_pipeline(Context())
    logger.info(
        "Subtitle preparation complete: %d episodes, %d languages",
        len(context.episodes),
        len(context.languages),
    )


if __name__ == "__main__":
    main()
