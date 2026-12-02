"""Vendor tesla_fleet_api into a built copy of the integration.

  python scripts/vendor.py build <integration dir>
      Install the manifest's tesla-fleet-api pin into <dir>/_vendor, point every
      import of it at the vendored copy, and swap the pin in the manifest for
      the library's own requirements.
  python scripts/vendor.py tests <tests dir>
      Point the tests' imports and mock targets at the vendored copy.

Home Assistant installs every integration's requirements into one shared
environment, where core's Tesla Fleet and Tessie pin their own tesla-fleet-api.
A vendored copy lets this integration run a different version beside theirs.
tesla-protocol stays shared: protobuf registers each .proto file once per
process, so two versions of it cannot load side by side.
"""

from importlib import metadata
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

LIBRARY = "tesla_fleet_api"
DISTRIBUTION = "tesla-fleet-api"
VENDORED = f"custom_components.teslemetry._vendor.{LIBRARY}"
IMPORT = re.compile(rf"^(\s*)(from|import) {LIBRARY}\b", re.MULTILINE)
STRING = re.compile(rf"([\"']){LIBRARY}\b")


def _rewrite(root: Path, *, strings: bool) -> None:
    """Point imports, and with strings also string literals, at the vendored copy.

    Strings are left alone in the library itself, where its name appears in
    docstrings and in the X-Library header the API reads.
    """
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        new = IMPORT.sub(rf"\1\2 {VENDORED}", text)
        if strings:
            new = STRING.sub(rf"\1{VENDORED}", new)
        if new != text:
            path.write_text(new, encoding="utf-8")


def build(integration: Path) -> None:
    """Vendor the pinned library into the integration at the given path."""
    manifest_path = integration / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pins = [r for r in manifest["requirements"] if r.startswith(f"{DISTRIBUTION}==")]
    if len(pins) != 1:
        sys.exit(f"manifest.json needs exactly one {DISTRIBUTION}== pin, found {pins}")

    vendor = integration / "_vendor"
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            ["uv", "pip", "install", "--quiet", "--no-deps", "--target", tmp, pins[0]],
            check=True,
        )
        dist = next(Path(tmp).glob(f"{LIBRARY}-*.dist-info"))
        shutil.copytree(
            Path(tmp) / LIBRARY,
            vendor / LIBRARY,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        for license_file in (dist / "licenses").iterdir():
            shutil.copy(license_file, vendor / LIBRARY / license_file.name)
        library_requirements = metadata.Distribution.at(dist).requires or []
    (vendor / "__init__.py").write_text(
        f'"""Vendored {DISTRIBUTION}, built by scripts/vendor.py."""\n',
        encoding="utf-8",
    )

    _rewrite(vendor, strings=False)
    _rewrite(integration, strings=True)
    left = [
        str(path)
        for path in integration.rglob("*.py")
        if IMPORT.search(path.read_text(encoding="utf-8"))
    ]
    if left:
        sys.exit(f"imports of {LIBRARY} left after vendoring: {left}")

    # The library's own requirements replace the pin, less those Home
    # Assistant already requires or the manifest already lists.
    provided = {
        canonicalize_name(Requirement(r).name)
        for r in [
            *(metadata.requires("homeassistant") or []),
            *manifest["requirements"],
        ]
    }
    manifest["requirements"] = [r for r in manifest["requirements"] if r != pins[0]]
    for raw in library_requirements:
        requirement = Requirement(raw)
        if (
            requirement.marker is None
            and canonicalize_name(requirement.name) not in provided
        ):
            manifest["requirements"].append(str(requirement))
    # Its loggers are now children of the integration's logger.
    manifest["loggers"] = [
        name for name in manifest.get("loggers", []) if name != LIBRARY
    ]
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    """Run the mode named on the command line."""
    match sys.argv[1:]:
        case ["build", integration]:
            build(Path(integration))
        case ["tests", tests]:
            _rewrite(Path(tests), strings=True)
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()
