import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import DraftParametersEditor from '../src/features/documents/components/DraftParametersEditor.vue';
import { ManagerDocumentSystemService, type ManagedDocumentItem, type SavedOfferBlock } from '../src/client';

const { confirmDialog } = vi.hoisted(() => ({ confirmDialog: vi.fn() }));
vi.mock('../src/services/ui-feedback', () => ({ confirmDialog }));
const wrappers: VueWrapper[] = [];
const document = { id: 77, order_id: 42, doc_type: 'contract', status: 'draft', date: '2026-10-09T00:00:00' } as ManagedDocumentItem;
beforeEach(() => {
  confirmDialog.mockReset().mockResolvedValue(true);
  vi.spyOn(ManagerDocumentSystemService, 'getManagerManagedDocumentDraftParameters').mockResolvedValue({
    issue_date: '2026-10-09', issue_city: 'Витебск', revision: 'a'.repeat(64), template_version_id: 3, has_editable_copy: true, total_amount: '1000.00',
  });
  vi.spyOn(ManagerDocumentSystemService, 'updateManagerManagedDocumentDraftParameters').mockResolvedValue(document);
});
afterEach(() => { wrappers.splice(0).forEach((wrapper) => wrapper.unmount()); vi.restoreAllMocks(); });
const mountEditor = async (selected = document) => {
  const wrapper = mount(DraftParametersEditor, { props: { document: selected } });
  wrappers.push(wrapper); await flushPromises(); return wrapper;
};

describe('saved draft parameters', () => {
  it('previews applicable profile blocks, preserves agreed wording and submits explicit overrides against the saved revision', async () => {
    const base = { mode: 'default' as const, source: 'scenario' as const, text: 'Типовой текст', default_text: 'Типовой текст', default_source: 'scenario' as const };
    vi.spyOn(ManagerDocumentSystemService, 'getManagerOfferTermProfiles').mockResolvedValue({ profiles: [
      { key: 'mixed_payment', label: 'Частичная предоплата', blocks: { payment: 'Часть авансом', special: 'Условие из набора', delivery: 'Новое условие' } },
    ] });
    vi.mocked(ManagerDocumentSystemService.getManagerManagedDocumentDraftParameters).mockResolvedValue({
      issue_date: '2026-10-09', revision: 'a'.repeat(64), has_editable_copy: false, template_version_id: 3,
      offer_terms: { payment: base, performance: base, special: base, introduction: base,
        delivery: { ...base, text: 'Срок согласован', default_text: 'Срок согласован', source: 'saved_commercial_terms' } },
    });
    const wrapper = await mountEditor({ ...document, doc_type: 'offer', legal_entity_id: 5 });
    await wrapper.get('[data-testid="offer-term-profile"]').setValue('mixed_payment');
    expect(wrapper.text()).toContain('Часть авансом');
    const paymentMode = wrapper.get('[data-testid="offer-mode-payment"]');
    await paymentMode.setValue('default');
    expect(wrapper.text()).not.toContain('Часть авансом');
    await paymentMode.setValue('hidden');
    expect(wrapper.find('[data-testid="offer-text-payment"]').exists()).toBe(false);
    await paymentMode.setValue('profile');
    expect(wrapper.text()).toContain('Часть авансом');
    expect(wrapper.text()).toContain('Срок согласован');
    expect(wrapper.text()).not.toContain('Новое условие');
    await wrapper.get('[data-testid="offer-mode-special"]').setValue('custom');
    const wording = wrapper.get<HTMLTextAreaElement>('[data-testid="offer-text-special"]');
    expect(wording.element.value).toBe('Условие из набора');
    await wording.setValue('Для этого КП');
    await wrapper.get('form').trigger('submit');
    expect(ManagerDocumentSystemService.updateManagerManagedDocumentDraftParameters).toHaveBeenCalledWith(77, {
      expected_revision: 'a'.repeat(64), reset_editable_copy: false,
      offer_terms: { profile_key: 'mixed_payment', special: { mode: 'custom', text: 'Для этого КП' } },
    });
  });

  it('distinguishes keeping, switching and removing saved profiles across draft revisions', async () => {
    const base: SavedOfferBlock = { mode: 'default', source: 'scenario', text: 'Типовая оплата', default_text: 'Типовая оплата', default_source: 'scenario' };
    const profileBlock = (label: string, text: string): SavedOfferBlock => ({
      ...base, mode: 'custom', source: 'profile', text, profile_label: label,
    });
    const protectedTerms = {
      delivery: { ...base, mode: 'custom' as const, source: 'operator' as const, text: 'Вручную' },
      performance: { ...base, mode: 'hidden' as const, source: 'operator' as const, text: null },
      introduction: { ...profileBlock('Архив', 'Из аннулированного КП'), inherited_document_id: 8 },
    };
    const special: SavedOfferBlock = { ...base, text: null, default_text: null, source: null, default_source: null };
    const catalogue = [
      { key: 'one', label: 'Первый', blocks: { payment: 'После поставки', special: 'Бюджет' } },
      { key: 'two', label: 'Второй', blocks: { payment: 'Аванс', introduction: 'Подмена' } },
      { key: 'three', label: 'Третий', blocks: { payment: 'Два платежа' } },
    ];
    vi.spyOn(ManagerDocumentSystemService, 'getManagerOfferTermProfiles').mockResolvedValue({ profiles: catalogue });
    for (const [index, nextKey] of ['two', 'three', null].entries()) {
      const previous = catalogue[index]!;
      const revision = String(index + 1).repeat(64);
      vi.mocked(ManagerDocumentSystemService.getManagerManagedDocumentDraftParameters).mockResolvedValue({
        issue_date: '2026-10-09', revision, has_editable_copy: false, template_version_id: 3,
        offer_terms: { ...protectedTerms, payment: profileBlock(previous.label, previous.blocks.payment),
          special: index === 0 ? { ...profileBlock(previous.label, 'Бюджет'), default_text: null, default_source: null } : special },
      });
      const wrapper = await mountEditor({ ...document, doc_type: 'offer', legal_entity_id: 5 });
      expect(wrapper.get('[data-testid="save-draft-parameters"]').attributes('disabled')).toBeDefined();
      const selector = wrapper.get<HTMLSelectElement>('[data-testid="offer-term-profile"]');
      const choice = [...selector.element.options].find(option => nextKey ? option.value === nextKey : option.text === 'Снять текущий набор')!;
      selector.element.selectedIndex = choice.index;
      await selector.trigger('change');
      expect(wrapper.get('[data-testid="offer-before-payment"]').text()).toContain(previous.blocks.payment);
      expect(wrapper.get('[data-testid="offer-mode-payment"]').element).toHaveProperty('value', nextKey ? 'profile' : 'default');
      expect(wrapper.get('[data-testid="offer-mode-special"]').element).toHaveProperty('value', 'default');
      expect(wrapper.get('[data-testid="offer-mode-performance"]').element).toHaveProperty('value', 'hidden');
      expect(wrapper.get('[data-testid="offer-text-introduction"]').element).toHaveProperty('value', 'Из аннулированного КП');
      expect(wrapper.get('[data-testid="offer-text-delivery"]').element).toHaveProperty('value', 'Вручную');
      await wrapper.get('form').trigger('submit');
      expect(ManagerDocumentSystemService.updateManagerManagedDocumentDraftParameters).toHaveBeenLastCalledWith(77, {
        expected_revision: revision, reset_editable_copy: false, offer_terms: { profile_key: nextKey },
      });
    }
  });

  it('saves a changed date on the existing draft without resetting manual edits', async () => {
    const wrapper = await mountEditor();
    await wrapper.get('[data-testid="draft-issue-date"]').setValue('2026-10-01');
    await wrapper.get('form').trigger('submit'); await flushPromises();
    expect(confirmDialog).not.toHaveBeenCalled();
    expect(ManagerDocumentSystemService.updateManagerManagedDocumentDraftParameters).toHaveBeenCalledWith(77, {
      issue_date: '2026-10-01', expected_revision: 'a'.repeat(64), reset_editable_copy: false,
    });
    expect(wrapper.emitted('saved')).toEqual([[false]]);
  });

  it('edits frozen repair facts and clears the former repair quote after a different verdict', async () => {
    const terms = { equipment: 'Блок S/N 200', verdict: 'repairable' as const, finding: 'Утечка', recommendation: 'Заменить теплообменник',
      cost: '210 BYN', term: '3 дня', restriction: 'До ремонта отключить' };
    vi.mocked(ManagerDocumentSystemService.getManagerManagedDocumentDraftParameters).mockResolvedValue({
      issue_date: '2026-11-05', repair_defect: terms, revision: 'b'.repeat(64), template_version_id: 3, has_editable_copy: false,
    });
    const wrapper = await mountEditor({ ...document, doc_type: 'repair_defect_act' });
    const field = (id: string) => wrapper.get<HTMLInputElement>(`[data-testid="repair-${id}"]`);
    expect(field('cost').element.value).toBe('210 BYN');
    await field('verdict').setValue('uneconomical');
    expect(field('cost').element.value).toBe('');
    await field('recommendation').setValue('Заменить блок');
    await wrapper.get('form').trigger('submit'); await flushPromises();
    expect(ManagerDocumentSystemService.updateManagerManagedDocumentDraftParameters).toHaveBeenCalledWith(77, {
      repair_defect: { ...terms, verdict: 'uneconomical', recommendation: 'Заменить блок', cost: null, term: null },
      expected_revision: 'b'.repeat(64), reset_editable_copy: false,
    });
  });

  it('edits a saved TN-2 using frozen sender defaults and keeps explicit clears and VAT', async () => {
    const sender = { legal_entity_id: 7, personally: true, authorized_name: '' };
    vi.mocked(ManagerDocumentSystemService.getManagerManagedDocumentDraftParameters).mockResolvedValue({
      issue_date: '2026-11-05', revision: 'c'.repeat(64), has_editable_copy: false, template_version_id: 3,
      tn2_personal_name: 'Иванов В. Г.', transport_terms: { tn2_sender: sender, tn2_vat_rate: '20' },
    });
    const wrapper = await mountEditor({ ...document, doc_type: 'tn2', tn2_print_enabled: true });
    expect(wrapper.get('[name=authorized_name]').element).toHaveProperty('value', '');
    expect(wrapper.get('[name=handed_name]').element).toHaveProperty('value', 'Иванов В. Г.');
    await wrapper.get('[name=handed_name]').setValue('Петров А. В.');
    await wrapper.get('form').trigger('submit');
    expect(ManagerDocumentSystemService.updateManagerManagedDocumentDraftParameters).toHaveBeenCalledWith(77, {
      expected_revision: 'c'.repeat(64), reset_editable_copy: false,
      transport_terms: { tn2_sender: { ...sender, handed_name: 'Петров А. В.' }, tn2_vat_rate: '20' },
    });
  });

  it('edits an old TN-2 without exposing, validating or replacing its saved vehicle details', async () => {
    vi.mocked(ManagerDocumentSystemService.getManagerManagedDocumentDraftParameters).mockResolvedValue({
      issue_date: '2026-11-05', revision: 'c'.repeat(64), has_editable_copy: false, template_version_id: 3,
      transport_terms: { driver_name: 'Из прежнего бланка', car_number: 'АА-01' },
    });
    const wrapper = await mountEditor({ ...document, doc_type: 'tn2' });
    expect(wrapper.find('[data-testid="transport-terms-panel"]').exists()).toBe(false);
    await wrapper.get('[data-testid="draft-issue-date"]').setValue('2026-11-06');
    await wrapper.get('form').trigger('submit'); await flushPromises();
    expect(ManagerDocumentSystemService.updateManagerManagedDocumentDraftParameters).toHaveBeenCalledWith(77, {
      issue_date: '2026-11-06', expected_revision: 'c'.repeat(64), reset_editable_copy: false,
    });
  });

  it('requires explicit confirmation before rebuilding an edited working copy', async () => {
    const wrapper = await mountEditor();
    await wrapper.get('[data-testid="draft-issue-city"]').setValue('Минск');
    confirmDialog.mockResolvedValueOnce(false);
    await wrapper.get('form').trigger('submit'); await flushPromises();
    expect(ManagerDocumentSystemService.updateManagerManagedDocumentDraftParameters).not.toHaveBeenCalled();
    await wrapper.get('form').trigger('submit'); await flushPromises();
    expect(confirmDialog).toHaveBeenCalledWith(expect.objectContaining({ title: 'Пересобрать рабочую копию?' }));
    expect(ManagerDocumentSystemService.updateManagerManagedDocumentDraftParameters).toHaveBeenCalledWith(77, {
      issue_city: 'Минск', expected_revision: 'a'.repeat(64), reset_editable_copy: true,
    });
  });

  it('keeps entered data when another tab already changed the draft', async () => {
    vi.mocked(ManagerDocumentSystemService.updateManagerManagedDocumentDraftParameters).mockRejectedValue(new Error('Параметры уже изменены в другой вкладке'));
    const wrapper = await mountEditor();
    await wrapper.get('[data-testid="draft-issue-date"]').setValue('2026-10-01');
    await wrapper.get('form').trigger('submit'); await flushPromises();
    expect(wrapper.get<HTMLInputElement>('[data-testid="draft-issue-date"]').element.value).toBe('2026-10-01');
    expect(wrapper.get('[role="alert"]').text()).toContain('другой вкладке');
    expect(wrapper.emitted('saved')).toBeUndefined();
  });
});
