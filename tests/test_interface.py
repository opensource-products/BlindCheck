from pathlib import Path

from blindcheck.interface import extract_from_source, extract_interface, interface_hash, module_name

SRC = '''
"""Module doc."""
from fastapi import FastAPI

app = FastAPI()
SECRET = "do-not-leak"


def public(a: int, b: str = "x", *, flag=False) -> bool:
    """Says yes."""
    return SECRET == "do-not-leak" and a > 0


def _private():
    pass


class Cart:
    """A cart."""

    def __init__(self, items=None):
        self.items = items or []

    def total(self, discount: float = 0) -> float:
        return sum(self.items)

    def _hidden(self):
        pass


@app.get("/items/{item_id}")
async def read_item(item_id: int):
    return {"id": item_id}
'''


def test_signatures_without_bodies():
    iface = extract_from_source(SRC, "shop.api")
    text = iface.render()
    assert "def public(a: int, b: str='x', *, flag=False) -> bool" in text
    assert "Says yes." in text
    assert "do-not-leak" not in text  # bodies and module constants never leak
    assert "_private" not in text and "_hidden" not in text
    assert "class Cart:" in text and "def total(self, discount: float=0) -> float" in text
    assert "GET /items/{item_id}  -> shop.api.read_item" in text


def test_extract_skips_tests_and_hash_is_stable(tmp_path: Path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "core.py").write_text("def f(x):\n    return x\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_core.py").write_text("def test_f():\n    pass\n")
    (tmp_path / "pkg" / "broken.py").write_text("def (:\n")
    iface = extract_interface(tmp_path)
    assert [f.qualname for f in iface.functions] == ["f"]
    h1 = interface_hash(iface)
    (tmp_path / "pkg" / "core.py").write_text("def f(x):\n    return x * 2  # body change only\n")
    assert interface_hash(extract_interface(tmp_path)) == h1


def test_module_name_src_layout():
    assert module_name(Path("src/pkg/mod.py")) == "pkg.mod"
    assert module_name(Path("pkg/__init__.py")) == "pkg"
