"""Testler için ortak yardımcılar."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "simulator"))
sys.path.insert(0, str(ROOT / "local"))


def load_module(name: str, relative_path: str):
    """İki Lambda'nın dosya adı da app.py olduğu için modüller yoldan yüklenir."""
    spec = importlib.util.spec_from_file_location(name, ROOT / relative_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
