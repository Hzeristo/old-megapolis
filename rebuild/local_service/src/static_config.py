"""Static release inputs shared by the service and Windows launchers."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class StaticConfig:
    revision: int
    root: Path
    catalog: Path
    cdn_cache: Path


def load_static_config(service_root: Path | None = None, *, revision: str | None = None) -> StaticConfig:
    """Read one release per launch. An explicit CLI revision bypasses the file."""
    service = Path(__file__).resolve().parents[1] if service_root is None else service_root.resolve()
    data = service / "data"
    source = service / "content/static_revision.txt"
    value = source.read_text(encoding="utf-8").strip() if revision is None else revision
    if not value.isascii() or not value.isdecimal() or int(value) < 1:
        raise ValueError(f"{source if revision is None else '--revision'} must be a positive integer")
    return StaticConfig(
        revision=int(value),
        root=data / "rev83782-test-static-root",
        catalog=data / "city_items_407_catalog.json",
        cdn_cache=data / "cdn_rev83782_asset_cache",
    )
