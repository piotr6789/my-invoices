"""Validation of JPK files against the vendored official schemas (no network)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from lxml import etree

SCHEMAS_DIR = Path(__file__).parent / "schemas"
SCHEMAS = {"v7m": "JPK_V7M_3.xsd", "ewp": "JPK_EWP_4.xsd", "fa": "JPK_FA_4.xsd"}


class _LocalSchemaResolver(etree.Resolver):
    def resolve(self, system_url: str, public_id: str, context: Any) -> Any:
        candidate = SCHEMAS_DIR / system_url.rsplit("/", 1)[-1]
        if system_url.startswith("http") and candidate.is_file():
            return self.resolve_filename(str(candidate), context)
        return None


@lru_cache(maxsize=len(SCHEMAS))
def _schema(kind: str) -> etree.XMLSchema:
    parser = etree.XMLParser(no_network=True)
    parser.resolvers.add(_LocalSchemaResolver())
    return etree.XMLSchema(etree.parse(str(SCHEMAS_DIR / SCHEMAS[kind]), parser))


def problems(kind: str, xml: bytes) -> list[str]:
    """Schema violations of a JPK document (empty when it is valid)."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    document = etree.fromstring(xml, parser)
    schema = _schema(kind)
    if schema.validate(document):
        return []
    return [f"line {e.line}: {e.message}" for e in schema.error_log]
