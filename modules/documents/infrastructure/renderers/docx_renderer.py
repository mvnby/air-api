"""Safe native DOCX rendering without executing template code."""

from __future__ import annotations

from copy import deepcopy
from collections import Counter
from io import BytesIO
from hashlib import sha256
import re
from typing import Iterable, Mapping

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import _Cell, _Row, Table
from docx.text.paragraph import Paragraph

from .contracts import (
    DocumentTemplateVersion,
    RenderContext,
    TableBlockSpec,
    TemplateValidationError,
    TemplateValidationIssue,
    TemplateValidationResult,
    make_rendered_docx,
)
from .docx_conditions import DocxConditionProcessor, iter_section_story_areas
from .docx_form_fields import flatten_legacy_form_fields
from .docx_content_controls import iter_story_roots, unwrap_content_controls
from .line_text import parse_line_text
from modules.documents.domain.roles import declared_role_edits
from modules.documents.domain.reviewed_party_references import REVIEWED_DOCX_SOURCES
from modules.documents.domain.offer_terms import OFFER_BLOCKS


_PLACEHOLDER_PATTERN = re.compile(r"{{\s*([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*)\s*}}")
_RAW_PLACEHOLDER_PATTERN = re.compile(r"{{(.*?)}}", re.DOTALL)
_OFFER_PARAGRAPH_FIELDS = frozenset({"offer.equipment", *(f"offer.{name}" for name in OFFER_BLOCKS)})


class ContextFieldError(ValueError):
    """The context contains data which the selected template has not approved."""


def _load_document(source: bytes):
    document = Document(BytesIO(source))
    unwrap_content_controls(document)
    return document


class NativeDocxRenderer:
    """Render DOCX from a whitelist rather than an expression language.

    Templates can contain only approved identifiers such as
    ``{{ customer.full_name }}``. No functions, filters, attribute traversal,
    or Python/Jinja expressions are evaluated.
    """

    def discover_placeholders(self, source: bytes) -> frozenset[str]:
        """Return syntactically valid placeholder names found in a DOCX.

        Discovery never expands the security catalogue; callers intersect the
        result with their server-owned allowlist before constructing a version.
        """
        return frozenset(self.discover_placeholder_counts(source))

    def discover_placeholder_counts(self, source: bytes) -> dict[str, int]:
        """Count every syntactically valid placeholder occurrence in a DOCX."""
        try:
            document = _load_document(source)
        except Exception as exc:
            raise ValueError(f"Template is not a readable DOCX: {exc}") from exc
        return self._placeholder_counts(document)

    def _placeholder_counts(self, document) -> dict[str, int]:
        discovered: Counter[str] = Counter()
        for paragraph, _location, _row_id in self._iter_paragraphs(document):
            parsed, _malformed = self._parse_placeholders(
                self._paragraph_text(paragraph)
            )
            discovered.update(parsed)
        return dict(discovered)

    def discover_content_control_omissions(
        self, source: bytes
    ) -> tuple[frozenset[str], frozenset[str]]:
        """Find identifiers omitted by the old content-control-blind scanner.

        This is a compatibility hint, not an allowlist. Application callers
        must intersect it with the server-owned placeholder catalogue.
        """
        document = Document(BytesIO(source))
        # Most templates have no controls; avoid traversing their paragraphs
        # twice, and never create missing header/footer parts during this probe.
        if not any(
            next(root.iter(qn("w:sdt")), None) is not None
            for root in iter_story_roots(document)
        ):
            return frozenset(), frozenset()
        fields_before = set(self._placeholder_counts(document))
        processor = DocxConditionProcessor()
        conditions_before = processor.discover(document)
        unwrap_content_controls(document)
        return (
            frozenset(self._placeholder_counts(document)) - fields_before,
            processor.discover(document) - conditions_before,
        )

    def discover_active_placeholders(
        self, source: bytes, conditions: Mapping[str, bool]
    ) -> frozenset[str]:
        counts, _ = self.inspect_active_content(source, conditions)
        return frozenset(counts)

    def inspect_active_content(
        self, source: bytes, conditions: Mapping[str, bool]
    ) -> tuple[Counter[str], tuple[str, ...]]:
        """Inspect the surviving body/table/header/footer branches once."""
        try:
            document = _load_document(flatten_legacy_form_fields(source))
        except Exception as exc:
            raise ValueError("Исходный DOCX шаблона повреждён или не читается") from exc
        if not isinstance(conditions, Mapping) or any(
            not isinstance(value, bool) for value in conditions.values()
        ):
            raise ValueError("Условные флаги снимка должны быть boolean")
        processor = DocxConditionProcessor()
        issues, _ = processor.validate(document, frozenset(conditions))
        if issues:
            raise ValueError("; ".join(issue.message for issue in issues))
        processor.render(document, conditions)
        fields: Counter[str] = Counter()
        paragraphs = tuple(self._paragraph_text(p) for p in self._iter_active_story_paragraphs(document))
        for text in paragraphs:
            parsed, _ = self._parse_placeholders(text)
            fields.update(parsed)
        return fields, paragraphs

    def _iter_active_story_paragraphs(self, document):
        # Readiness only: disabled first/even stories are not document requirements.
        # Choose active containers before deduplication so inherited stories used by
        # a later section are included even if disabled in the preceding section.
        containers = [document]
        for section in document.sections:
            containers.extend((section.header, section.footer))
            if section.different_first_page_header_footer:
                containers.extend(
                    (section.first_page_header, section.first_page_footer)
                )
            if document.settings.odd_and_even_pages_header_footer:
                containers.extend((section.even_page_header, section.even_page_footer))
        seen: set[object] = set()
        for container in containers:
            for paragraph in container.paragraphs:
                if paragraph._p not in seen:
                    seen.add(paragraph._p)
                    yield paragraph
            for table in container.tables:
                for row in table.rows:
                    for cell in row.cells:
                        for paragraph, _location, _row in self._iter_cell_paragraphs(
                            cell, "readiness", row._tr, seen
                        ):
                            yield paragraph

    def discover_conditions(self, source: bytes) -> frozenset[str]:
        """Return safe condition identifiers found in conditional markers."""
        try:
            document = _load_document(source)
        except Exception as exc:
            raise ValueError(f"Template is not a readable DOCX: {exc}") from exc
        return DocxConditionProcessor().discover(document)

    def validate(
        self,
        template: DocumentTemplateVersion,
        context: RenderContext | None = None,
    ) -> TemplateValidationResult:
        try:
            document = _load_document(template.source)
        except Exception as exc:  # python-docx exposes several ZIP/XML exceptions
            return TemplateValidationResult(
                (
                    TemplateValidationIssue(
                        "invalid_docx",
                        f"Template is not a readable DOCX: {exc}",
                        "document",
                    ),
                )
            )

        issues: list[TemplateValidationIssue] = []
        blocks = {block.name: block for block in template.table_blocks}
        row_block_by_field = {
            field: block
            for block in template.table_blocks
            for field in block.row_fields
        }
        known = set(template.field_catalog) | set(blocks) | set(row_block_by_field)
        anchor_locations: dict[str, list[str]] = {name: [] for name in blocks}
        row_fields_by_row: dict[object, set[str]] = {}
        anchored_rows: dict[object, set[str]] = {}
        scalar_placeholders: set[str] = set()

        condition_issues, used_conditions = DocxConditionProcessor().validate(
            document, template.condition_catalog
        )
        issues.extend(condition_issues)

        for paragraph, location, row_id in self._iter_paragraphs(document):
            parsed, malformed = self._parse_placeholders(
                self._paragraph_text(paragraph)
            )
            for raw in malformed:
                issues.append(
                    TemplateValidationIssue(
                        "malformed_placeholder",
                        f"Malformed placeholder {raw!r}",
                        location,
                        raw,
                    )
                )
            for placeholder in parsed:
                if placeholder not in known:
                    issues.append(
                        TemplateValidationIssue(
                            "unknown_placeholder",
                            f"Placeholder '{placeholder}' is not in this template version's catalogue",
                            location,
                            placeholder,
                        )
                    )
                elif placeholder in blocks:
                    if row_id is None:
                        issues.append(
                            TemplateValidationIssue(
                                "table_anchor_outside_table",
                                f"Table anchor '{placeholder}' must be inside a DOCX table row",
                                location,
                                placeholder,
                            )
                        )
                    else:
                        anchor_locations[placeholder].append(location)
                        anchored_rows.setdefault(row_id, set()).add(placeholder)
                elif placeholder in row_block_by_field:
                    if row_id is None:
                        issues.append(
                            TemplateValidationIssue(
                                "row_placeholder_outside_table",
                                f"Row placeholder '{placeholder}' must be inside its table anchor row",
                                location,
                                placeholder,
                            )
                        )
                    else:
                        row_fields_by_row.setdefault(row_id, set()).add(placeholder)
                else:
                    scalar_placeholders.add(placeholder)

        for name, locations in anchor_locations.items():
            if not locations:
                issues.append(
                    TemplateValidationIssue(
                        "missing_table_anchor",
                        f"Table block '{name}' has no '{{{{ {name} }}}}' anchor in the template",
                        "document",
                        name,
                    )
                )
            elif len(locations) > 1:
                issues.append(
                    TemplateValidationIssue(
                        "duplicate_table_anchor",
                        f"Table block '{name}' has {len(locations)} anchors; exactly one is required",
                        ", ".join(locations),
                        name,
                    )
                )
        for row_id, fields in row_fields_by_row.items():
            anchors = anchored_rows.get(row_id, set())
            for field_name in fields:
                expected_anchor = row_block_by_field[field_name].name
                if expected_anchor not in anchors:
                    issues.append(
                        TemplateValidationIssue(
                            "row_placeholder_without_anchor",
                            f"Row placeholder '{field_name}' must share a row with '{{{{ {expected_anchor} }}}}'",
                            f"table-row:{row_id}",
                            field_name,
                        )
                    )
        for row_id, anchors in anchored_rows.items():
            row_fields = row_fields_by_row.get(row_id, set())
            for anchor in anchors:
                if any(
                    row_block_by_field[field].name != anchor for field in row_fields
                ):
                    issues.append(
                        TemplateValidationIssue(
                            "mixed_table_blocks",
                            f"Anchor '{anchor}' cannot share a row with fields from another table block",
                            f"table-row:{row_id}",
                            anchor,
                        )
                    )

        if context is not None:
            issues.extend(
                self._validate_context(
                    template,
                    context,
                    scalar_placeholders,
                    row_fields_by_row,
                    used_conditions,
                )
            )
        return TemplateValidationResult(tuple(issues))

    def _party_role_projection(self, document, role_type, source):
        paragraphs = [paragraph for paragraph, _, _ in self._iter_paragraphs(document)]
        texts = ["".join(node.text or "" for node in p._p.iter(qn("w:t"))) for p in paragraphs]
        reviewed_source = sha256(source).hexdigest() in REVIEWED_DOCX_SOURCES
        edits = declared_role_edits(texts, role_type, reviewed_source=reviewed_source)
        return zip(paragraphs, edits)

    def check_party_roles(self, source, conditions, role_type):
        document = _load_document(flatten_legacy_form_fields(source))
        DocxConditionProcessor().render(document, conditions)
        self._party_role_projection(document, role_type, source)

    def render(self, template: DocumentTemplateVersion, context: RenderContext):
        validation = self.validate(template, context)
        if not validation.is_valid:
            if all(issue.code.startswith("context_") for issue in validation.issues):
                raise ContextFieldError(
                    "; ".join(issue.message for issue in validation.issues)
                )
            raise TemplateValidationError(validation)

        document = _load_document(flatten_legacy_form_fields(template.source))
        DocxConditionProcessor().render(document, context.conditions)
        if context.document_role_type is not None:
            for paragraph, edits in self._party_role_projection(document, context.document_role_type, template.source):
                nodes = list(paragraph._p.iter(qn("w:t")))
                for start, end, value in reversed(edits):
                    offset = 0
                    for node in nodes:
                        text = node.text or ""
                        stop = offset + len(text)
                        if start < stop and offset < end:
                            prefix = text[:max(0, start - offset)]
                            suffix = text[max(0, end - offset):]
                            self._set_text(node, prefix + (value if offset <= start else "") + suffix)
                        offset = stop
        rendered_rows = set()
        for table, _ in self._iter_tables(document):
            rendered_rows.update(self._render_table_blocks(table, template.table_blocks, context))
        for paragraph, _, _ in self._iter_paragraphs(document):
            if paragraph._p in rendered_rows:
                continue
            if not self._render_offer_paragraphs(paragraph, context.values):
                self._replace_placeholders(paragraph, context.values)

        self._remove_empty_trailing_paragraph_after_table(document)

        output = BytesIO()
        document.save(output)
        return make_rendered_docx(output.getvalue(), template)

    def _render_offer_paragraphs(self, paragraph, values) -> bool:
        # Only whole-paragraph offer placeholders can expand into separate paragraphs.
        marker = _PLACEHOLDER_PATTERN.fullmatch(self._paragraph_text(paragraph).strip())
        if not marker or marker[1] not in _OFFER_PARAGRAPH_FIELDS:
            return False
        field = marker[1]
        lines = [line.strip() for line in values.get(field, "").splitlines() if line.strip()]
        element = paragraph._p
        if not lines:
            element.getparent().remove(element)
            return True
        for line in lines[1:]:
            clone = deepcopy(paragraph._p)
            element.addnext(clone)
            self._replace_placeholders(Paragraph(clone, paragraph._parent), {field: line})
            element = clone
        self._replace_placeholders(paragraph, {field: lines[0]})
        return True

    @staticmethod
    def _remove_empty_trailing_paragraph_after_table(document) -> None:
        """Drop a non-content paragraph that would create a blank final page.

        Word requires a paragraph after a table while editing, and Google Docs
        exports one at the end of the document.  When the signature table fills
        the previous page, that otherwise invisible paragraph can spill onto a
        blank page.  Keep paragraphs containing any renderable OOXML content;
        only the final, truly empty paragraph immediately after a table is safe
        to remove from the generated artifact.
        """
        body = document._element.body
        content = [child for child in body.iterchildren() if child.tag != qn("w:sectPr")]
        if len(content) < 2:
            return

        previous, trailing = content[-2:]
        if previous.tag != qn("w:tbl") or trailing.tag != qn("w:p"):
            return

        rendered_tags = {
            qn("w:t"),
            qn("w:tab"),
            qn("w:br"),
            qn("w:drawing"),
            qn("w:object"),
            qn("w:pict"),
            qn("w:sym"),
            qn("w:fldChar"),
            qn("w:instrText"),
            qn("w:noBreakHyphen"),
        }
        if any(node.tag in rendered_tags for node in trailing.iter()):
            return

        body.remove(trailing)

    def _validate_context(
        self,
        template: DocumentTemplateVersion,
        context: RenderContext,
        scalar_placeholders: set[str],
        row_fields_by_row: Mapping[object, set[str]],
        used_conditions: set[str],
    ) -> list[TemplateValidationIssue]:
        issues: list[TemplateValidationIssue] = []
        for field_name in sorted(set(context.values) - set(template.field_catalog)):
            issues.append(
                TemplateValidationIssue(
                    "context_unknown_field",
                    f"Context field '{field_name}' is not approved by this template version",
                    "context.values",
                    field_name,
                )
            )
        for field_name in sorted(scalar_placeholders - set(context.values)):
            issues.append(
                TemplateValidationIssue(
                    "context_missing_field",
                    f"Context does not provide required field '{field_name}'",
                    "context.values",
                    field_name,
                )
            )

        for condition_name in sorted(
            set(context.conditions) - set(template.condition_catalog)
        ):
            issues.append(
                TemplateValidationIssue(
                    "context_unknown_condition",
                    f"Context condition '{condition_name}' is not approved by this template version",
                    "context.conditions",
                    condition_name,
                )
            )
        for condition_name in sorted(used_conditions - set(context.conditions)):
            issues.append(
                TemplateValidationIssue(
                    "context_missing_condition",
                    f"Context does not provide required condition '{condition_name}'",
                    "context.conditions",
                    condition_name,
                )
            )

        blocks = {block.name: block for block in template.table_blocks}
        for table_name in sorted(set(context.table_rows) - set(blocks)):
            issues.append(
                TemplateValidationIssue(
                    "context_unknown_table",
                    f"Context table '{table_name}' is not approved by this template version",
                    "context.table_rows",
                    table_name,
                )
            )
        used_fields: dict[str, set[str]] = {name: set() for name in blocks}
        for fields in row_fields_by_row.values():
            for field_name in fields:
                for block in template.table_blocks:
                    if field_name in block.row_fields:
                        used_fields[block.name].add(field_name)
                        break
        for table_name, rows in context.table_rows.items():
            block = blocks.get(table_name)
            if block is None:
                continue
            for index, row in enumerate(rows):
                for field_name in sorted(set(row) - set(block.row_fields)):
                    issues.append(
                        TemplateValidationIssue(
                            "context_unknown_row_field",
                            f"Table '{table_name}' row {index + 1} has unapproved field '{field_name}'",
                            f"context.table_rows.{table_name}[{index}]",
                            field_name,
                        )
                    )
                for field_name in sorted(used_fields[table_name] - set(row)):
                    issues.append(
                        TemplateValidationIssue(
                            "context_missing_row_field",
                            f"Table '{table_name}' row {index + 1} lacks required field '{field_name}'",
                            f"context.table_rows.{table_name}[{index}]",
                            field_name,
                        )
                    )
        return issues

    def _render_table_blocks(
        self,
        table: Table,
        blocks: Iterable[TableBlockSpec],
        context: RenderContext,
    ) -> set:
        rendered = set()
        for block in blocks:
            template_rows = [
                row
                for row in table.rows
                if block.name in self._placeholders_in_row(row)
            ]
            if not template_rows:
                continue
            template_row = template_rows[0]
            insert_at = list(table._tbl).index(template_row._tr)
            for row_values in context.table_rows.get(block.name, ()):
                cloned_tr = deepcopy(template_row._tr)
                table._tbl.insert(insert_at, cloned_tr)
                insert_at += 1
                fields = dict(context.values)
                fields.update(row_values)
                fields[block.name] = ""
                for cell in _Row(cloned_tr, table).cells:
                    for paragraph in cell.paragraphs:
                        if paragraph._p not in rendered:
                            self._replace_placeholders(paragraph, fields)
                            rendered.add(paragraph._p)
            table._tbl.remove(template_row._tr)
        return rendered

    def _placeholders_in_row(self, row: _Row) -> set[str]:
        return {
            field
            for cell in row.cells
            for paragraph in cell.paragraphs
            for field in self._parse_placeholders(self._paragraph_text(paragraph))[0]
        }

    @staticmethod
    def _paragraph_text(paragraph: Paragraph) -> str:
        return "".join(node.text or "" for node in paragraph._p.iter(qn("w:t")))

    @staticmethod
    def _parse_placeholders(text: str) -> tuple[list[str], list[str]]:
        valid_matches = list(_PLACEHOLDER_PATTERN.finditer(text))
        valid_spans = {(match.start(), match.end()) for match in valid_matches}
        malformed = [
            match.group(0)
            for match in _RAW_PLACEHOLDER_PATTERN.finditer(text)
            if (match.start(), match.end()) not in valid_spans
            and not match.group(1).strip().startswith(("#if", "/if"))
        ]
        if "{{" in text and not _RAW_PLACEHOLDER_PATTERN.search(text):
            malformed.append("{{")
        return [match.group(1) for match in valid_matches], malformed

    def _replace_placeholders(
        self, paragraph: Paragraph, values: Mapping[str, str]
    ) -> None:
        nodes = list(paragraph._p.iter(qn("w:t")))
        source = "".join(node.text or "" for node in nodes)
        matches = list(_PLACEHOLDER_PATTERN.finditer(source))
        if not matches:
            return
        positions: list[tuple[int, int]] = []
        cursor = 0
        for node in nodes:
            end = cursor + len(node.text or "")
            positions.append((cursor, end))
            cursor = end
        for match in reversed(matches):
            field = match.group(1)
            if field not in values:
                continue
            start_node, start_offset = self._locate(positions, match.start())
            end_node, end_offset = self._locate(positions, match.end(), is_end=True)
            replacement = values[field]
            if field == "line.title":
                start_text = nodes[start_node].text or ""
                end_text = nodes[end_node].text or ""
                if start_node != end_node:
                    for index in range(start_node + 1, end_node):
                        self._set_text(nodes[index], "")
                    self._set_text(nodes[end_node], end_text[end_offset:])
                self._insert_line_text(
                    nodes[start_node], start_text[:start_offset], replacement,
                    end_text[end_offset:] if start_node == end_node else "",
                )
                continue
            if start_node == end_node:
                text = nodes[start_node].text or ""
                self._set_text(
                    nodes[start_node],
                    text[:start_offset] + replacement + text[end_offset:],
                )
            else:
                start_text = nodes[start_node].text or ""
                end_text = nodes[end_node].text or ""
                self._set_text(
                    nodes[start_node], start_text[:start_offset] + replacement
                )
                for index in range(start_node + 1, end_node):
                    self._set_text(nodes[index], "")
                self._set_text(nodes[end_node], end_text[end_offset:])

    def _insert_line_text(self, node, prefix: str, value: str, suffix: str) -> None:
        """Split a template run while retaining its font and surrounding content."""
        run = node.getparent()
        parent = run.getparent()
        properties = run.find(qn("w:rPr"))
        following = list(run)[list(run).index(node) + 1:]
        self._set_text(node, prefix)
        position = parent.index(run) + 1
        parts = parse_line_text(value)
        has_emphasis = any(part.bold or part.italic for part in parts)
        for part in parts:
            formatted = OxmlElement("w:r")
            if properties is not None:
                formatted.append(deepcopy(properties))
            for enabled, tag in ((part.bold, "w:b"), (part.italic, "w:i")):
                if enabled or has_emphasis:
                    props = formatted.find(qn("w:rPr"))
                    if props is None:
                        props = OxmlElement("w:rPr")
                        formatted.insert(0, props)
                    existing = props.find(qn(tag))
                    if existing is not None:
                        props.remove(existing)
                    emphasis = OxmlElement(tag)
                    if not enabled:
                        emphasis.set(qn("w:val"), "0")
                    props.append(emphasis)
            text = OxmlElement("w:t")
            formatted.append(text)
            self._set_text(text, part.text)
            parent.insert(position, formatted)
            position += 1
        tail = OxmlElement("w:r")
        if properties is not None:
            tail.append(deepcopy(properties))
        text = OxmlElement("w:t")
        tail.append(text)
        self._set_text(text, suffix)
        for child in following:
            tail.append(child)
        parent.insert(position, tail)

    @staticmethod
    def _set_text(node, value: str) -> None:
        parts = value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        NativeDocxRenderer._set_text_node(node, parts[0])
        if len(parts) == 1:
            return

        parent = node.getparent()
        position = parent.index(node) + 1
        for part in parts[1:]:
            parent.insert(position, OxmlElement("w:br"))
            position += 1
            text_node = OxmlElement("w:t")
            NativeDocxRenderer._set_text_node(text_node, part)
            parent.insert(position, text_node)
            position += 1

    @staticmethod
    def _set_text_node(node, value: str) -> None:
        node.text = value
        space_attr = qn("xml:space")
        if value.startswith(" ") or value.endswith(" "):
            node.set(space_attr, "preserve")
        elif space_attr in node.attrib:
            del node.attrib[space_attr]

    @staticmethod
    def _locate(
        positions: list[tuple[int, int]], position: int, *, is_end: bool = False
    ) -> tuple[int, int]:
        for index, (start, end) in enumerate(positions):
            if start <= position < end or (is_end and position == end):
                return index, position - start
        index = len(positions) - 1
        return index, positions[index][1] - positions[index][0]

    def _iter_paragraphs(self, document):
        # Keep the XML nodes themselves alive while walking. Python may reuse
        # ``id()`` values for short-lived wrapper objects, which previously made
        # valid table anchors disappear nondeterministically during validation.
        seen: set[object] = set()
        for paragraph in document.paragraphs:
            if paragraph._p not in seen:
                seen.add(paragraph._p)
                yield paragraph, "body", None
        for table, location in self._iter_tables(document):
            for row_index, row in enumerate(table.rows):
                for cell_index, cell in enumerate(row.cells):
                    yield from self._iter_cell_paragraphs(
                        cell,
                        f"{location}.row[{row_index}].cell[{cell_index}]",
                        row._tr,
                        seen,
                    )
        for section_index, section in enumerate(document.sections):
            for name, area in iter_section_story_areas(section):
                for paragraph in area.paragraphs:
                    if paragraph._p not in seen:
                        seen.add(paragraph._p)
                        yield paragraph, f"section[{section_index}].{name}", None
                for table_index, table in enumerate(area.tables):
                    for row_index, row in enumerate(table.rows):
                        for cell_index, cell in enumerate(row.cells):
                            yield from self._iter_cell_paragraphs(
                                cell,
                                f"section[{section_index}].{name}.table[{table_index}].row[{row_index}].cell[{cell_index}]",
                                row._tr,
                                seen,
                            )

    def _iter_cell_paragraphs(
        self, cell: _Cell, location: str, row_id: object, seen: set[object]
    ):
        for paragraph in cell.paragraphs:
            if paragraph._p not in seen:
                seen.add(paragraph._p)
                yield paragraph, location, row_id
        for table_index, table in enumerate(cell.tables):
            for row_index, row in enumerate(table.rows):
                for cell_index, nested_cell in enumerate(row.cells):
                    yield from self._iter_cell_paragraphs(
                        nested_cell,
                        f"{location}.table[{table_index}].row[{row_index}].cell[{cell_index}]",
                        row._tr,
                        seen,
                    )

    def _iter_tables(self, document):
        seen: set[object] = set()
        yield from self._iter_table_collection(document.tables, "body", seen)
        for section_index, section in enumerate(document.sections):
            for name, area in iter_section_story_areas(section):
                yield from self._iter_table_collection(
                    area.tables,
                    f"section[{section_index}].{name}",
                    seen,
                )

    def _iter_table_collection(
        self, tables: Iterable[Table], location: str, seen: set[object]
    ):
        for table_index, table in enumerate(tables):
            if table._tbl in seen:
                continue
            seen.add(table._tbl)
            table_location = f"{location}.table[{table_index}]"
            yield table, table_location
            for row_index, row in enumerate(table.rows):
                for cell_index, cell in enumerate(row.cells):
                    yield from self._iter_table_collection(
                        cell.tables,
                        f"{table_location}.row[{row_index}].cell[{cell_index}]",
                        seen,
                    )
