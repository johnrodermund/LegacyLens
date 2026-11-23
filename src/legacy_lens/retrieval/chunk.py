"""Chunks of the OFBiz corpus for retrieval (spec, Retrieval).

Java is chunked with tree-sitter: one chunk per method or constructor, named ``Class.method``
with the innermost enclosing type, a javadoc kept with its method, and one ``class_header`` per
top-level type (package, imports, the declaration and its fields). Groovy is chunked by
method declaration line, because the only Groovy grammar on PyPI (tree-sitter-groovy 0.1.2)
reports errors on 57 of the 74 accounting scripts; a method ends at the first later line that
is a lone ``}`` at the method's own indentation, which is how OFBiz formats every method.
XML is chunked by element: ``<entity>``, ``<view-entity>``, ``<service>`` and minilang's
``<simple-method>`` and ``<simple-map-processor>``. Lines are 1-based and inclusive.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path, PurePosixPath


@dataclass(frozen=True)
class Chunk:
    kind: str  # java_method, class_header, groovy_method, entity, service, minilang_method
    name: str
    path: str
    start_line: int
    end_line: int
    text: str


def chunk_file(path: str, text: str) -> list[Chunk]:
    suffix = PurePosixPath(path).suffix
    if suffix == ".java":
        return chunk_java(path, text)
    if suffix == ".groovy":
        return chunk_groovy(path, text)
    if suffix == ".xml":
        return chunk_xml(path, text)
    return []


# --- Java ---

_TYPES = {"class_declaration", "interface_declaration", "enum_declaration", "record_declaration",
          "annotation_type_declaration"}
_METHODS = {"method_declaration", "constructor_declaration", "compact_constructor_declaration",
            "annotation_type_element_declaration"}
_FIELDS = {"field_declaration", "constant_declaration"}


@cache
def _java_parser():
    import tree_sitter_java
    from tree_sitter import Language, Parser

    return Parser(Language(tree_sitter_java.language()))


def chunk_java(path: str, text: str) -> list[Chunk]:
    data = text.encode("utf-8")
    root = _java_parser().parse(data).root_node
    lines = text.splitlines()
    chunks: list[Chunk] = []
    first = True
    for node in root.named_children:
        if node.type in _TYPES:
            chunks.append(_java_header(path, lines, node, from_top=first))
            first = False
            _java_members(path, data, node, chunks)
    return chunks


def _body(type_node):
    return type_node.child_by_field_name("body")


def _members(type_node):
    body = _body(type_node)
    if body is None:
        return []
    out = []
    for child in body.named_children:
        if child.type == "enum_body_declarations":
            out.extend(child.named_children)
        else:
            out.append(child)
    return out


def _java_header(path: str, lines: list[str], node, from_top: bool) -> Chunk:
    start = 0 if from_top else _with_javadoc(node).start_point.row
    open_row = _body(node).start_point.row if _body(node) is not None else node.end_point.row
    rows = list(range(start, open_row + 1))
    for member in _members(node):
        if member.type in _FIELDS:
            rows.extend(range(member.start_point.row, member.end_point.row + 1))
    rows = sorted(set(rows))
    name = node.child_by_field_name("name").text.decode("utf-8")
    return Chunk("class_header", name, path, rows[0] + 1, rows[-1] + 1, "\n".join(lines[r] for r in rows))


def _with_javadoc(node):
    prev = node.prev_sibling
    if prev is not None and prev.type == "block_comment" and prev.text.startswith(b"/**"):
        return prev
    return node


def _java_members(path: str, data: bytes, type_node, chunks: list[Chunk]) -> None:
    owner = type_node.child_by_field_name("name").text.decode("utf-8")
    for member in _members(type_node):
        if member.type in _METHODS:
            start = _with_javadoc(member)
            name = member.child_by_field_name("name").text.decode("utf-8")
            chunks.append(Chunk("java_method", f"{owner}.{name}", path, start.start_point.row + 1,
                                member.end_point.row + 1,
                                data[start.start_byte:member.end_byte].decode("utf-8")))
        elif member.type in _TYPES:
            _java_members(path, data, member, chunks)


# --- Groovy ---

_MODIFIER = r"(?:public|private|protected|static|final|synchronized|abstract|def|void)"
_TYPE = r"(?:[A-Z][\w.]*(?:<[^()]*>)?(?:\[\])*|boolean|int|long|double|float|char|byte|short)"
_GROOVY_METHOD = re.compile(
    rf"^(?P<indent>[ \t]*)(?:(?:{_MODIFIER}|{_TYPE})\s+)+(?P<name>[a-z_]\w*)\s*\([^)]*\)\s*"
    r"(?:throws\s+[\w.,\s]+)?\{\s*$")
# The start of a signature that goes on past its line: name and "(" but no ") {" yet.
_GROOVY_HEAD = re.compile(rf"^[ \t]*(?:(?:{_MODIFIER}|{_TYPE})\s+)+[a-z_]\w*\s*\([^)]*$")
_SIGNATURE_LINES = 8
_GROOVY_CLASS = re.compile(r"^(?P<indent>[ \t]*)(?:\w+\s+)*class\s+(?P<name>\w+)")
_NOT_METHODS = {"if", "for", "while", "switch", "catch", "synchronized", "return", "new"}


def chunk_groovy(path: str, text: str) -> list[Chunk]:
    lines = text.splitlines()
    stem = PurePosixPath(path).stem
    covered: set[int] = set()
    chunks: list[Chunk] = []
    i = 0
    while i < len(lines):
        m, last = _groovy_signature(lines, i)
        if not m or m["name"] in _NOT_METHODS:
            i += 1
            continue
        indent = m["indent"]
        end = next((j for j in range(last + 1, len(lines)) if lines[j].rstrip() == indent + "}"), None)
        if end is None:  # not formatted the OFBiz way: leave it to the header
            i += 1
            continue
        start = _groovy_start(lines, i, indent)
        owner = _groovy_owner(lines, i, indent) or stem
        chunks.append(Chunk("groovy_method", f"{owner}.{m['name']}", path, start + 1, end + 1,
                            "\n".join(lines[start:end + 1])))
        covered.update(range(start, end + 1))
        i = end + 1
    rest = [r for r in range(len(lines)) if r not in covered]
    if any(lines[r].strip() for r in rest):
        last = max(r for r in rest if lines[r].strip())
        header = Chunk("class_header", stem, path, 1, last + 1,
                       "\n".join(lines[r] for r in rest if r <= last))
        chunks.insert(0, header)
    return chunks


def _groovy_signature(lines: list[str], row: int):
    """The method signature starting at ``row`` and the row it ends on, or (None, row)."""
    m = _GROOVY_METHOD.match(lines[row])
    if m or not _GROOVY_HEAD.match(lines[row]):
        return m, row
    for last in range(row + 1, min(row + _SIGNATURE_LINES, len(lines))):
        if lines[last].rstrip().endswith("{"):
            joined = " ".join(l.strip() if k else l for k, l in enumerate(lines[row:last + 1]))
            return _GROOVY_METHOD.match(joined), last
    return None, row


def _groovy_start(lines: list[str], row: int, indent: str) -> int:
    """The method's first line, taking in the annotations and the javadoc right above it."""
    start = row
    while start > 0 and lines[start - 1].startswith(indent) and lines[start - 1].strip().startswith("@"):
        start -= 1
    if start > 0 and lines[start - 1].strip().endswith("*/"):
        j = start - 1
        while j > 0 and not lines[j].strip().startswith("/*"):
            j -= 1
        if lines[j].strip().startswith("/**"):
            start = j
    return start


def _groovy_owner(lines: list[str], row: int, indent: str) -> str | None:
    """The class a method sits in: the nearest class declared above it with less indentation."""
    for j in range(row - 1, -1, -1):
        m = _GROOVY_CLASS.match(lines[j])
        if m and len(m["indent"]) < len(indent):
            return m["name"]
    return None


# --- XML ---

_XML_KINDS = {"entity": "entity", "view-entity": "entity", "service": "service",
              "simple-method": "minilang_method", "simple-map-processor": "minilang_method"}
_XML_START = re.compile(r"<(entity|view-entity|service|simple-method|simple-map-processor)(?=[\s/>])")
_XML_NAME = {"entity": "entity-name", "view-entity": "entity-name", "service": "name",
             "simple-method": "method-name", "simple-map-processor": "name"}


def chunk_xml(path: str, text: str) -> list[Chunk]:
    # Comments are blanked, keeping their newlines, so a commented-out element is not a chunk.
    masked = re.sub(r"<!--.*?-->", lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.S)
    chunks: list[Chunk] = []
    pos = 0
    while (m := _XML_START.search(masked, pos)) is not None:
        tag = m.group(1)
        tag_end = masked.find(">", m.end())
        if tag_end < 0:
            break
        start_tag = masked[m.start():tag_end + 1]
        if start_tag.endswith("/>"):
            end = tag_end + 1
        else:
            close = masked.find(f"</{tag}>", tag_end)
            if close < 0:
                break
            end = close + len(tag) + 3
        name = re.search(rf'\s{_XML_NAME[tag]}="([^"]*)"', start_tag)
        if name:
            chunks.append(Chunk(_XML_KINDS[tag], name.group(1), path, masked.count("\n", 0, m.start()) + 1,
                                masked.count("\n", 0, end) + 1, text[m.start():end]))
        pos = end
    return chunks


# --- corpus ---

FRAMEWORK_API = ["Delegator", "GenericValue", "GenericEntity", "EntityQuery", "DispatchContext",
                 "LocalDispatcher", "ServiceUtil", "UtilMisc"]
ENTITY_MODELS = ["accounting", "party", "order", "product"]


def corpus_files(ofbiz_src: Path) -> list[Path]:
    """The spec's corpus under an OFBiz source tree, sorted by path. A framework API class or an
    entity model that is missing raises FileNotFoundError: that is a broken corpus."""
    src = Path(ofbiz_src)
    apps = src / "applications"
    files: set[Path] = set()
    for name in FRAMEWORK_API:
        found = [p for p in (src / "framework").rglob(f"{name}.java")
                 if "src/main/java" in p.as_posix()]
        if len(found) != 1:
            raise FileNotFoundError(f"framework API {name}: expected one source file, found {len(found)}")
        files.add(found[0])
    for model in ENTITY_MODELS:
        f = apps / "datamodel" / "entitydef" / f"{model}-entitymodel.xml"
        if not f.is_file():
            raise FileNotFoundError(f"entity model {f}")
        files.add(f)
    files.update(apps.rglob("*.java"))
    files.update(apps.rglob("*.groovy"))
    files.update((apps / "accounting" / "minilang").rglob("*.xml"))
    files.update((apps / "accounting" / "servicedef").glob("*.xml"))
    return sorted((f for f in files if f.is_file()), key=lambda p: p.as_posix())
