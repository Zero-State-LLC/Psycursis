"""Puts the web decks into the installed package. Everything else is configured in pyproject.toml."""

from __future__ import annotations

from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

# What `psycursis --serve-decks` serves: the three pages and every file they load from `examples/`.
DECK_FILES = (
    "obstacle_course.html",
    "swarm_playground.html",
    "trace_cinema.html",
    "psycursis_chrome.css",
    "psycursis_fx.js",
    "psycursis_webgl.js",
    "swarm_blackboard.js",
)


class BuildWithDecks(build_py):
    """Copies the decks to `psycursis/decks`. An editable install reads `examples/` directly."""

    def _decks(self) -> dict[str, str]:
        if self.editable_mode:
            return {}
        target = Path(self.build_lib) / "psycursis" / "decks"
        return {str(target / name): str(Path("examples") / name) for name in DECK_FILES}

    def run(self) -> None:
        super().run()
        for target, source in self._decks().items():
            self.mkpath(str(Path(target).parent))
            self.copy_file(source, target)

    def get_outputs(self, include_bytecode: bool = True) -> list[str]:
        return [*super().get_outputs(include_bytecode), *self._decks()]

    def get_output_mapping(self) -> dict[str, str]:
        return {**super().get_output_mapping(), **self._decks()}

    def get_source_files(self) -> list[str]:  # what a source archive must contain
        return [*super().get_source_files(), *(f"examples/{name}" for name in DECK_FILES)]


setup(cmdclass={"build_py": BuildWithDecks})
