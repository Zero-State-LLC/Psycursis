"""The web decks must also work from an installed package, which has no `examples/` folder."""

from __future__ import annotations

import ast
import re
import shutil
from pathlib import Path

import pytest
from _http_helpers import http_raw

from psycursis import cli

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def _packaged_files() -> set[str]:
    for node in ast.parse((ROOT / "setup.py").read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "DECK_FILES":
            return set(ast.literal_eval(node.value))
    raise AssertionError("setup.py has no DECK_FILES")


def test_every_file_the_decks_load_is_packaged() -> None:
    needed, todo = set(), [p.name for p in EXAMPLES.glob("*.html")]
    while todo:
        name = todo.pop()
        if name in needed:
            continue
        needed.add(name)
        text = (EXAMPLES / name).read_text(encoding="utf-8")
        mentioned = re.findall(r"[\"'(/]([\w.-]+\.(?:html|js|css|json|svg|png|woff2?))\b", text)
        todo += [m for m in mentioned if (EXAMPLES / m).is_file()]
    assert len(needed) >= 7
    assert _packaged_files() == needed


def test_decks_show_the_current_version_once() -> None:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    for name in sorted(_packaged_files()):
        text = (EXAMPLES / name).read_text(encoding="utf-8")
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)  # comments may name older versions
        shown = re.findall(r"psycursis\W{0,3}(?:<span>)?v(\d+(?:\.\d+)+)", text, flags=re.IGNORECASE)
        assert shown == ([version] if name.endswith(".html") else []), f"{name} shows {shown}, not {version}"


def test_installed_package_serves_its_own_decks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    decks = tmp_path / "psycursis" / "decks"
    decks.mkdir(parents=True)
    for name in _packaged_files():
        shutil.copy(EXAMPLES / name, decks / name)
    (decks / "only-here.txt").write_text("installed copy", encoding="utf-8")
    monkeypatch.setattr(cli, "__file__", str(tmp_path / "psycursis" / "cli.py"))

    httpd, _thread, url = cli.start_decks_http_server(port=0)
    try:
        base = url.rsplit("/", 1)[0]
        assert http_raw(url)[0] == 200
        for name in [*_packaged_files(), "only-here.txt"]:
            status, _headers, body = http_raw(f"{base}/{name}")
            assert (status, body) == (200, (decks / name).read_bytes()), name
    finally:
        httpd.shutdown()
        httpd.server_close()
