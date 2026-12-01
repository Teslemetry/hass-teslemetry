"""Compile strings.json into translations/en.json.

Resolves the [%key:...%] references the way core's script.translations does,
against the strings of the installed homeassistant package. With --check, exit
1 if translations/en.json is not the compiled strings.json.
"""

import json
from pathlib import Path
import re
import sys

import homeassistant

INTEGRATION = Path(__file__).parent.parent / "custom_components" / "teslemetry"
CORE = Path(homeassistant.__file__).parent
REFERENCE = re.compile(r"\[%key:([a-z0-9_]+(?:::[a-z0-9-_]+)+)%\]")


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _flatten(tree: dict, prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in tree.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(_flatten(value, f"{name}::"))
        elif isinstance(value, str):
            flat[name] = value
    return flat


def _substitute(value: str, flat: dict[str, str]) -> str:
    for key in REFERENCE.findall(value):
        if key not in flat:
            sys.exit(f"Missing reference '{key}'")
        value = value.replace(f"[%key:{key}%]", _substitute(flat[key], flat))
    return value


def _compile(tree: dict, flat: dict[str, str]) -> dict:
    return {
        key: _compile(value, flat)
        if isinstance(value, dict)
        else _substitute(value, flat)
        for key, value in tree.items()
    }


def main() -> int:
    """Write or check translations/en.json."""
    strings = _load(INTEGRATION / "strings.json")
    sources = _load(CORE / "strings.json")
    sources["component"] = {
        path.parent.name: _load(path) for path in CORE.glob("components/*/strings.json")
    }
    sources["component"]["teslemetry"] = strings
    compiled = json.dumps(_compile(strings, _flatten(sources)), indent=2) + "\n"
    target = INTEGRATION / "translations" / "en.json"
    if "--check" in sys.argv[1:]:
        if target.read_text(encoding="utf-8") != compiled:
            print(f"{target} is out of date: run python scripts/translations.py")
            return 1
        return 0
    target.write_text(compiled, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
