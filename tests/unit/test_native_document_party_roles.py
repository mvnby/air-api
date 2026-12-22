from datetime import date
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

from docx import Document
import pytest
from models import DocumentTemplate, DocumentTemplateVersion as StoredTemplateVersion

from modules.documents.application.context_builder import DocumentContextSelection
from modules.documents.application.party_roles import resolve_party_roles
from modules.documents.domain.roles import ROLE_FORMS
from modules.documents.infrastructure.renderers import DocumentTemplateVersion, NativeDocxRenderer, RenderContext
from modules.documents.infrastructure.renderers.docx_party_roles import detect_template_role_type


def source_bytes(document):
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


@pytest.mark.parametrize('role_type', list(ROLE_FORMS))
def test_roles_inflect_and_preserve_formatting_without_replacing_customer_data(role_type):
    d = Document()
    p = d.add_paragraph('“Исполнитель” не является продавцом комплектующих “Заказчика”. Сохраняет гарантию продавца или изготовителя. ')
    p.add_run('{{ seller.').bold = True
    p.add_run('role_nom }}').bold = True
    p.add_run(' {{ customer.full_name }}')
    from modules.documents.domain.roles import party_role_values
    template = DocumentTemplateVersion(template_key='act', version=1, source=source_bytes(d),
                                      field_catalog=frozenset({'seller.role_nom', 'customer.full_name'}))
    values = {'seller.role_nom': party_role_values(role_type)['seller.role_nom'], 'customer.full_name': 'ООО «Покупатель»'}
    output = NativeDocxRenderer().render(template, RenderContext(values=values, document_role_type=role_type))
    result = Document(BytesIO(output.content))
    assert result.paragraphs[0].text == f'“Исполнитель” не является продавцом комплектующих “Заказчика”. Сохраняет гарантию продавца или изготовителя. {ROLE_FORMS[role_type][0].nom.capitalize()} ООО «Покупатель»'


def test_existing_snapshots_without_role_leave_template_literals_unchanged():
    d = Document()
    d.add_paragraph('Исполнитель — Заказчик')
    template = DocumentTemplateVersion(template_key='act', version=1, source=source_bytes(d), field_catalog=frozenset())
    result = NativeDocxRenderer().render(template, RenderContext(values={}))
    assert Document(BytesIO(result.content)).paragraphs[0].text == 'Исполнитель — Заказчик'


@pytest.mark.parametrize('text,expected', [
    ('Продавец и Покупатель', 'seller_buyer'),
    ('Исполнителем и Заказчиком', 'executor_customer'),
    ('Подрядчик — Заказчик', 'contractor_customer'),
    ('Продавцом и Плательщиком', 'seller_payer'),
    ('Исполнителю и Плательщику', 'executor_payer'),
    ('Продавец Покупатель Исполнитель Заказчик', None),
    ('{{ seller.legal_name }} и {{ customer.full_name }}', None),
])
def test_template_role_detection_is_unambiguous(text, expected):
    d = Document()
    d.add_paragraph(text)
    assert detect_template_role_type(source_bytes(d)) == expected


def selection(role=None):
    return DocumentContextSelection(order_id=1, document_type='act', legal_entity_id=2, issue_date=date(2026, 9, 18), document_role_type=role)


def order(role='seller_buyer'):
    return SimpleNamespace(tenant_id=1, document_role_type=role, customer_contract=None)


@pytest.mark.asyncio
@pytest.mark.parametrize('basis_role', list(ROLE_FORMS))
async def test_frozen_basis_beats_order_and_template_and_explicit_choice_wins(basis_role):
    basis = SimpleNamespace(render_snapshot={'meta': {'document_role_type': basis_role}})
    args = dict(order=order(), base_document=basis, base_contract=None, template=SimpleNamespace(document_role_type='executor_customer'))
    assert await resolve_party_roles(AsyncMock(), selection=selection(), **args) == (basis_role, 'basis')
    assert await resolve_party_roles(AsyncMock(), selection=selection('executor_customer'), **args) == ('executor_customer', 'explicit')


@pytest.mark.asyncio
async def test_customer_contract_beats_conflicting_order_override_in_auto_mode():
    assert await resolve_party_roles(AsyncMock(), selection=selection(), order=order(), base_document=None, base_contract=SimpleNamespace(document_role_type='executor_customer')) == ('executor_customer', 'basis')


@pytest.mark.asyncio
async def test_historical_basis_uses_exact_version_not_current_template():
    d = Document()
    d.add_paragraph('Подрядчик — Заказчик')
    storage = SimpleNamespace(read_persisted=AsyncMock(return_value=source_bytes(d)))
    version = StoredTemplateVersion(id=7, template_id=5, version=3, renderer='docx', source_storage_key='source', source_filename='old.docx', checksum_sha256='checksum')
    template = DocumentTemplate(id=5, tenant_id=1, name='Old contract', doc_type='contract')
    session = SimpleNamespace(get=AsyncMock(side_effect=lambda model, _id: template if model is DocumentTemplate else version))
    basis = SimpleNamespace(render_snapshot={}, template_version_id=7, document_template_id=5)
    assert await resolve_party_roles(session, selection=selection(), order=order(), base_document=basis, base_contract=None, template_storage=storage) == ('contractor_customer', 'basis_template')
    assert storage.read_persisted.call_args.kwargs['version'] == 3
    assert storage.read_persisted.call_args.kwargs['tenant_id'] == 1
    template.tenant_id = 2
    with pytest.raises(ValueError, match='не принадлежит'):
        await resolve_party_roles(session, selection=selection(), order=order(), base_document=basis, base_contract=None, template_storage=storage)


@pytest.mark.asyncio
async def test_template_default_and_detected_roles_are_available_without_contract():
    assert await resolve_party_roles(AsyncMock(), selection=selection(), order=order(None), base_document=None, base_contract=None, template=SimpleNamespace(document_role_type='executor_customer')) == ('executor_customer', 'template')
    assert await resolve_party_roles(AsyncMock(), selection=selection(), order=order(None), base_document=None, base_contract=None) == ('seller_buyer', 'default')


@pytest.mark.asyncio
async def test_current_template_source_uses_order_tenant_with_real_version_model():
    document = Document()
    document.add_paragraph('Исполнитель и Заказчик')
    storage = SimpleNamespace(read_persisted=AsyncMock(return_value=source_bytes(document)))
    version = StoredTemplateVersion(
        id=7, template_id=5, version=3, renderer='docx',
        source_storage_key='source', source_filename='current.docx', checksum_sha256='checksum',
    )
    assert await resolve_party_roles(
        AsyncMock(), selection=selection(), order=order(None),
        base_document=None, base_contract=None, version=version, template_storage=storage,
    ) == ('executor_customer', 'template')
    assert storage.read_persisted.call_args.kwargs['tenant_id'] == 1


@pytest.mark.parametrize("prefix,suffix", [("", ":"), ("именуемый в дальнейшем «", "»")])
def test_old_party_heading_requires_migration_when_role_changes(prefix, suffix):
    source = Document()
    paragraph = source.add_heading(level=2)
    paragraph.add_run(prefix + "Про").bold = True
    paragraph.add_run("давец" + suffix)
    template = DocumentTemplateVersion(template_key="contract", version=1, source=source_bytes(source), field_catalog=frozenset())
    with pytest.raises(ValueError, match="Обозначение стороны"):
        NativeDocxRenderer().render(template, RenderContext(values={}, document_role_type="executor_customer"))
    result = NativeDocxRenderer().render(template, RenderContext(values={}, document_role_type="seller_buyer"))
    assert Document(BytesIO(result.content)).paragraphs[0].text == prefix + "Продавец" + suffix


def test_native_skips_hidden_heading_and_preserves_marker_like_table_data():
    from modules.documents.infrastructure.renderers import TableBlockSpec
    d = Document()
    d.add_paragraph("{{#if seller.hidden}}")
    d.add_heading("ПРОДАВЕЦ", level=2)
    d.add_paragraph("{{/if seller.hidden}}")
    heading = d.add_heading(level=2)
    heading.add_run("{{ seller.").bold = True
    heading.add_run("role_nom }}").bold = True
    d.add_table(rows=1, cols=1).cell(0, 0).text = "{{ lines }}{{ line.title }}"
    template = DocumentTemplateVersion(template_key="contract", version=1, source=source_bytes(d),
        field_catalog=frozenset({"seller.role_nom"}), condition_catalog=frozenset({"seller.hidden"}),
        table_blocks=(TableBlockSpec("lines", frozenset({"line.title"})),))
    context = RenderContext(values={"seller.role_nom": "Исполнитель"}, document_role_type="executor_customer",
        conditions={"seller.hidden": False}, table_rows={"lines": [{"line.title": "ООО {{ seller.role_nom }}"}]})
    rendered = Document(BytesIO(NativeDocxRenderer().render(template, context).content))
    assert [p.text for p in rendered.paragraphs if p.text] == ["Исполнитель"]
    assert rendered.paragraphs[0].runs[0].bold and rendered.paragraphs[0].style.name == "Heading 2"
    assert rendered.tables[0].cell(0, 0).text == "ООО {{ seller.role_nom }}"


def test_historical_snapshot_with_role_keeps_literal_preview_but_new_draft_checks_declarations():
    from modules.documents.application.artifact_helpers import build_render_inputs

    doc = Document()
    doc.add_paragraph('Продавец — Покупатель')
    source = source_bytes(doc)
    args = dict(template=SimpleNamespace(id=1, doc_type='contract'),
                version=SimpleNamespace(version=1, source_filename='contract.docx', placeholder_schema={}),
                source=source)
    snapshot = {'meta': {'document_role_type': 'executor_customer'}, 'values': {}}
    renderer = NativeDocxRenderer()
    preview = renderer.render(*build_render_inputs(**args, snapshot=snapshot, read_only_preview=True))
    assert Document(BytesIO(preview.content)).paragraphs[0].text == 'Продавец — Покупатель'
    with pytest.raises(ValueError, match='Замените объявление'):
        renderer.render(*build_render_inputs(**args, snapshot=snapshot))
    snapshot['meta']['party_role_marker_version'] = 1
    with pytest.raises(ValueError, match='Замените объявление'):
        renderer.render(*build_render_inputs(**args, snapshot=snapshot, read_only_preview=True))
