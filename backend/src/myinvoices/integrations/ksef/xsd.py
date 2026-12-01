"""Validation of FA(3) invoice XML: the official XSD plus KSeF's technical rules.

The official schema imports its base types from ``crd.gov.pl``. The base schemas are vendored in
``schemas/`` and a resolver maps those URLs to the local files, so validation never touches the
network. XML is parsed without entity resolution or network access (no XXE).
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from lxml import etree

SCHEMAS_DIR = Path(__file__).parent / "schemas"
FA3_SCHEMA_FILE = SCHEMAS_DIR / "schemat_FA3_v1-0E.xsd"
MAX_INVOICE_BYTES = 1_000_000  # KSeF limit for an invoice without attachments

# Characters KSeF refuses (docs: faktury/weryfikacja-faktury.md).
_NONCHARACTERS = "".join(
    f"{chr(plane * 0x10000 + 0xFFFE)}-{chr(plane * 0x10000 + 0xFFFF)}" for plane in range(1, 17)
)
_DISCOURAGED = re.compile("[--﷐-﷯" + _NONCHARACTERS + "]")
_PROCESSING_INSTRUCTION = re.compile(rb"<\?(?!xml[\s?])")
_ENCODING_DECLARATION = re.compile(rb'^<\?xml[^>]*encoding\s*=\s*["\']([^"\']+)["\']')


class _LocalSchemaResolver(etree.Resolver):
    """Serve the imported base schemas from the vendored copies instead of the internet."""

    def resolve(self, system_url: str, public_id: str, context: Any) -> Any:
        name = system_url.rsplit("/", 1)[-1]
        candidate = SCHEMAS_DIR / name
        if system_url.startswith("http") and candidate.is_file():
            return self.resolve_filename(str(candidate), context)
        return None


def secure_parser() -> etree.XMLParser:
    """A parser for untrusted XML: no entity expansion, no network, no DTD loading."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        huge_tree=False,
        remove_comments=False,
    )


@lru_cache(maxsize=1)
def fa3_schema() -> etree.XMLSchema:
    parser = etree.XMLParser(no_network=True)
    parser.resolvers.add(_LocalSchemaResolver())
    return etree.XMLSchema(etree.parse(str(FA3_SCHEMA_FILE), parser))


def technical_problems(xml: bytes) -> list[str]:
    """KSeF rules beyond the schema: UTF-8 without BOM, no processing instructions, size, chars."""
    problems: list[str] = []
    if xml.startswith(b"\xef\xbb\xbf"):
        problems.append("the file must not start with a UTF-8 byte order mark")
    if len(xml) > MAX_INVOICE_BYTES:
        problems.append(f"the invoice exceeds {MAX_INVOICE_BYTES} bytes")
    declared = _ENCODING_DECLARATION.match(xml.lstrip(b"\xef\xbb\xbf"))
    if declared and declared.group(1).decode("ascii", "replace").lower().replace("_", "-") not in (
        "utf-8",
        "utf8",
    ):
        problems.append("the XML declaration must not name an encoding other than UTF-8")
    if _PROCESSING_INSTRUCTION.search(xml):
        problems.append("processing instructions are not allowed")
    try:
        text = xml.decode("utf-8")
    except UnicodeDecodeError:
        problems.append("the file is not valid UTF-8")
        return problems
    if _DISCOURAGED.search(text):
        problems.append("the invoice contains Unicode characters that KSeF rejects")
    return problems


def validate_fa3(xml: bytes) -> list[str]:
    """Return every problem found (an empty list means the invoice is acceptable)."""
    problems = technical_problems(xml)
    try:
        document = etree.fromstring(xml, parser=secure_parser())
    except etree.XMLSyntaxError as error:
        return [*problems, f"not well-formed XML: {error}"]
    schema = fa3_schema()
    if not schema.validate(document):
        problems.extend(f"line {e.line}: {e.message}" for e in schema.error_log)
    return problems
