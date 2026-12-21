import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import LeadSourceReviewModal from '../src/components/leads/LeadSourceReviewModal.vue';

import { managerSession } from '../src/services/manager-session';
import { canNavigateAway } from '../src/services/unsaved-navigation-guard';

enableAutoUnmount(afterEach);
const owner = { username: 'test', tenant_id: 1, storefront_id: 1, status: 'active', is_system_tenant: true, is_platform_owner: true };
const sourceApi = vi.hoisted(() => ({
  preview: vi.fn(), apply: vi.fn(), analyze: vi.fn(), downloadOriginal: vi.fn(), draft: vi.fn(), prepare: vi.fn(), save: vi.fn(),
}));
const savedPreview = vi.fn();
const analyzedPreview = vi.fn();
vi.mock('../src/components/leads/TenderStudy.vue', () => ({
  default: { props: ['initial'], template: '<div data-testid="study">{{ initial?.summary?.status }}</div>' },
}));
const scenariosApi = vi.hoisted(() => ({ getManagerOrderScenarios: vi.fn() }));
vi.mock('../src/services/order-source-review', () => ({ orderSourceReviewApi: sourceApi, downloadSourceOriginal: sourceApi.downloadOriginal }));
vi.mock('../src/api', () => ({ api: scenariosApi }));

const preview = {
  order_id: 41,
  source_code: 'belzakupki', external_id: 'T-12', source_url: 'https://example.test/tender', title: 'Поставка',
  customer: { name: 'ООО Заказчик', inn: '123456789', type: 'company', email: 'office@example.test' },
  contacts: [{ email: 'tender@example.test', purpose: 'submission' as const, source: 'Письмо', evidence: 'Направить предложения на tender@example.test' }],
  related_customers: [{ name: 'Филиал', inn: '987654321', type: 'company' as const, email: 'branch@example.test', bank_name: 'Банк филиала', bic: 'BIC-F', iban: 'BY-F' }],
  submission: { method: 'email' as const, email: 'tender@example.test', source: 'Документ', evidence: 'Предложения направить по email' },
  existing_customer_id: null, work_summary: 'Обслуживание кондиционеров', equipment_details: '2 блока',
  current_scenario: { workflow_type: 'sales_installation', service_type: 'turnkey', label: 'Продажа + монтаж' },
  suggested_scenario: { workflow_type: 'maintenance', service_type: 'maintenance', label: 'Обслуживание' },
  objects: [{ address: 'Минск, Ленина, 1', equipment: [{ brand: 'Daikin', model: 'A1', quantity: 2 }] }],
  field_sources: { 'customer.name': 'Карточка закупки', 'customer.inn': 'Текст документа', 'objects.0.address': 'Текст документа', 'objects.0.equipment.0': 'Текст документа' },
  documents: [{ id: 'doc-1', name: 'ТЗ.pdf', download_url: '/api/manager/orders/41/source-documents/doc-1', extracted_text: 'Техническое задание' }],
  analysis_source: 'reviewed' as const,
  warnings: [],
};

describe('LeadSourceReviewModal', () => {
  afterEach(() => {
    vi.useRealTimers();
    managerSession.auth.value = null;
  });
  beforeEach(() => {
    vi.resetAllMocks();
    managerSession.auth.value = owner;
    sourceApi.preview.mockResolvedValue(preview);
    sourceApi.draft.mockImplementation(async (id) => ({
      order_id: id, version: 3, preview: await savedPreview(), status: 'ready', values: {},
    }));
    sourceApi.save.mockImplementation(async (id, version, values) => ({
      order_id: id, version: version + 1, values, status: 'ready', preview,
    }));
    sourceApi.analyze.mockImplementation(async (id, version) => {
      const result = await analyzedPreview();
      const last = sourceApi.save.mock.calls.at(-1)?.[2];
      return {
        order_id: id, version: version + 1, status: 'ready', preview: result,
        values: last ? {
          customer: last.customer, customer_action: last.customer_action, related_customer_selected: last.related_customer_selected,
          scenario_key: last.scenario_changed ? last.scenario_key : undefined, scenario_changed: last.scenario_changed,
          edited_fields: last.edited_fields.filter((k: string) => k.startsWith('customer.')),
        } : {},
      };
    });
    savedPreview.mockResolvedValue(preview);
    sourceApi.apply.mockResolvedValue({ order_id: 41, customer_id: 9, attachment_ids: [1], applied_fields: ['customer'] });
    analyzedPreview.mockRejectedValue(new Error('AI unavailable'));
    sourceApi.downloadOriginal.mockResolvedValue(undefined);
    scenariosApi.getManagerOrderScenarios.mockResolvedValue({ items: [
      { workflow_type: 'sales_installation', service_type: 'turnkey', label: 'Продажа + монтаж' },
      { workflow_type: 'maintenance', service_type: 'maintenance', label: 'Обслуживание' },
      { workflow_type: 'service_work', service_type: null, label: 'Работы' },
    ] });
  });

  it('explicitly prepares the work from the linked Goszakupki documents', async () => {
    const sourceUrl = 'https://goszakupki.by/single-source/view/3876716';
    const mirror = { ...preview, source_code: 'gias_by', documents_source_url: sourceUrl, analysis_source: 'source' };
    const work = 'Демонтировать исправную сплит-систему и установить оба блока на новом месте.';
    savedPreview.mockResolvedValue(mirror);
    let finishAnalysis!: (result: unknown) => void;
    analyzedPreview.mockReturnValue(new Promise((resolve) => { finishAnalysis = resolve; }));
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    expect(sourceApi.analyze).not.toHaveBeenCalled();
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await flushPromises();
    expect(sourceApi.analyze).toHaveBeenCalledExactlyOnceWith(41, 3, ['doc-1'], false);
    expect(wrapper.get('a[href="' + sourceUrl + '"]').text()).toBe('ТЗ с Госзакупок');
    expect(wrapper.get('[role="status"]').text()).toContain('Читаем выбранные документы');
    finishAnalysis({ ...mirror, work_summary: work, analysis_source: 'ai' });
    await flushPromises();
    expect(wrapper.get('#source-work-heading').text()).toBe('Что хочет заказчик');
    expect(wrapper.get<HTMLTextAreaElement>('textarea[placeholder="Состав работ"]').element.value).toBe(work);
    expect(wrapper.text()).toContain('Сохранено');
    expect(sourceApi.apply).not.toHaveBeenCalled();
  });

  it('keeps confirmed work when the linked originals are available on reopening', async () => {
    savedPreview.mockResolvedValue({
      ...preview, documents_source_url: 'https://goszakupki.by/single-source/view/3876716',
      analysis_source: 'reviewed', work_summary: 'Состав подтверждён менеджером',
    });
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41 } });
    await flushPromises();
    expect(sourceApi.analyze).not.toHaveBeenCalled();
    expect(wrapper.get<HTMLTextAreaElement>('textarea[placeholder="Состав работ"]').element.value).toBe('Состав подтверждён менеджером');
  });

  it('moves a reviewed tender with one explicit action and without a price', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    expect(wrapper.text()).toContain('ТЗ.pdf');
    expect(wrapper.text()).toContain('Подача по email · tender@example.test');
    expect(wrapper.text()).toContain('Направить предложения на tender@example.test');
    expect(wrapper.get<HTMLSelectElement>('select[aria-label="Сценарий заказа"]').element.value).toBe('maintenance:maintenance');
    expect(wrapper.find('input[placeholder*="Цен"]').exists()).toBe(false);
    expect(wrapper.get('button.btn-mini').text()).toBe('В переговоры');
    expect(wrapper.get('button.btn-mini').attributes('disabled')).toBeUndefined();
    expect(wrapper.text()).not.toContain('Подтверждаю применение проверенных данных');
    expect(sourceApi.apply).not.toHaveBeenCalled();
    await wrapper.get('button.btn-mini').trigger('click'); await flushPromises();

    expect(sourceApi.apply).toHaveBeenCalledWith(41, expect.objectContaining({
      customer_action: 'create', workflow_type: 'maintenance', service_type: 'maintenance',
      document_ids: ['doc-1'], objects: [{ address: 'Минск, Ленина, 1', equipment: [{ brand: 'Daikin', model: 'A1', quantity: 2 }] }],
    }));
    expect(wrapper.emitted('applied')?.[0]?.[0]).toEqual(expect.objectContaining({ orderId: 41, customerId: 9 }));
  });

  it('shows explicit platform and unknown submission states with their evidence', async () => {
    savedPreview.mockResolvedValueOnce({ ...preview, submission: { method: 'platform', url: 'https://etp.example.test/t/1', source: 'Документ', evidence: 'Подача через электронную площадку' } });
    const platform = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41 } });
    await flushPromises();
    expect(platform.text()).toContain('Подача через ЭТП');
    expect(platform.get('a[href="https://etp.example.test/t/1"]').text()).toContain('Открыть ЭТП');
    expect(platform.text()).toContain('Подача через электронную площадку');
    platform.unmount();

    savedPreview.mockResolvedValueOnce({ ...preview, submission: { method: 'unknown', evidence: 'В документах не найдено указаний' } });
    const unknown = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41 } });
    await flushPromises();
    expect(unknown.text()).toContain('Способ подачи требует уточнения');
    expect(unknown.text()).toContain('В документах не найдено указаний');
  });

  it('selects a related branch as a complete draft and applies only that branch UNP and bank', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    await wrapper.get('input[placeholder="Название или имя"]').setValue('Вручную исправлено');
    await wrapper.findAll('button').find((button) => button.text().includes('Филиал'))!.trigger('click');
    expect((wrapper.get('input[placeholder="Название или имя"]').element as HTMLInputElement).value).toBe('Филиал');
    expect((wrapper.get('input[placeholder="Название банка"]').element as HTMLInputElement).value).toBe('Банк филиала');
    expect((wrapper.get('input[placeholder="Email"]').element as HTMLInputElement).value).toBe('branch@example.test');
    expect(wrapper.text()).toContain('tender@example.test');
    expect(wrapper.text()).toContain('Название · Данные филиала из источника');
    await wrapper.findAll('button').find((button) => button.text().includes('Основной заказчик'))!.trigger('click');
    expect(wrapper.text()).toContain('Название · Карточка закупки');
    await wrapper.findAll('button').find((button) => button.text().includes('Филиал'))!.trigger('click');
    await wrapper.findAll('input[type="checkbox"]').at(-1)!.setValue(true);
    await wrapper.get('button.btn-mini').trigger('click'); await flushPromises();
    expect(sourceApi.apply).toHaveBeenCalledWith(41, expect.objectContaining({
      customer_action: 'create',
      customer: expect.objectContaining({ name: 'Филиал', inn: '987654321', bank_name: 'Банк филиала', bic: 'BIC-F', iban: 'BY-F', email: 'branch@example.test' }),
      submission: preview.submission,
    }));
  });

  it('keeps the selected branch separate when AI refreshes the parent requisites', async () => {
    analyzedPreview.mockResolvedValueOnce({ ...preview, customer: { ...preview.customer, phone: '+375291234567' } });
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    await wrapper.findAll('button').find((button) => button.text().includes('Филиал'))!.trigger('click');
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await flushPromises();
    expect((wrapper.get('input[placeholder="Телефон"]').element as HTMLInputElement).value).toBe('');
    expect((wrapper.get('input[placeholder="УНП"]').element as HTMLInputElement).value).toBe('987654321');
    expect(wrapper.text()).toContain('Название · Данные филиала из источника');
    await wrapper.findAll('button').find((button) => button.text().includes('Основной заказчик'))!.trigger('click');
    expect((wrapper.get('input[placeholder="Телефон"]').element as HTMLInputElement).value).toBe('+375291234567');
  });

  it('sends customer draft fields alongside an existing match and normalizes OCR UNP characters', async () => {
    savedPreview.mockResolvedValueOnce({ ...preview, existing_customer_id: 17, customer: { ...preview.customer, inn: 'ЗОI l23456' } });
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41 } });
    await flushPromises();
    expect(wrapper.text()).toContain('дополнят пустые реквизиты');
    expect(wrapper.get<HTMLInputElement>('input[placeholder="УНП"]').element.value).toBe('ЗОI l23456');
    await wrapper.findAll('input[type="checkbox"]').at(-1)!.setValue(true);
    await wrapper.get('button.btn-mini').trigger('click'); await flushPromises();
    expect(sourceApi.apply).toHaveBeenCalledWith(41, expect.objectContaining({
      customer_action: 'existing', customer_id: 17,
      customer: expect.objectContaining({ inn: '301123456' }),
    }));
  });

  it.each(['ЗОI l2345', '12345X789'])('blocks apply when a submitted draft has invalid UNP %s', async (inn) => {
    savedPreview.mockResolvedValueOnce({ ...preview, customer: { ...preview.customer, inn } });
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    expect(wrapper.text()).toContain('УНП должен содержать ровно 9 цифр');
    await wrapper.findAll('input[type="checkbox"]').at(-1)!.setValue(true);
    expect(wrapper.get('button.btn-mini').attributes('disabled')).toBeDefined();
    expect(sourceApi.apply).not.toHaveBeenCalled();
  });

  it('copies a contact email into the draft only after an explicit selection', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    expect((wrapper.get('input[placeholder="Email"]').element as HTMLInputElement).value).toBe('office@example.test');
    await wrapper.findAll('button').find((button) => button.text() === 'Использовать как email клиента')!.trigger('click');
    expect((wrapper.get('input[placeholder="Email"]').element as HTMLInputElement).value).toBe('tender@example.test');
  });

  it('fills only empty customer fields from refreshed analysis and keeps manager edits', async () => {
    analyzedPreview.mockResolvedValueOnce({
      ...preview, customer: { ...preview.customer, name: 'Извлечённое имя', email: 'new@example.test', bank_name: 'Новый банк' },
      contacts: [{ email: 'new@example.test', purpose: 'general', source: 'Новый файл', evidence: 'Контакт' }],
      related_customers: [{ name: 'Новый филиал', inn: '555555555', bank_name: 'Банк 2' }],
      submission: { method: 'platform', url: 'https://etp.example.test', evidence: 'Новый анализ' },
    });
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    await wrapper.get('input[placeholder="Название или имя"]').setValue('Вручную исправлено');
    await wrapper.get('input[placeholder="Название банка"]').setValue('Банк менеджера');
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await flushPromises();
    expect((wrapper.get('input[placeholder="Название или имя"]').element as HTMLInputElement).value).toBe('Вручную исправлено');
    expect((wrapper.get('input[placeholder="Название банка"]').element as HTMLInputElement).value).toBe('Банк менеджера');
    expect((wrapper.get('input[placeholder="Email"]').element as HTMLInputElement).value).toBe('office@example.test');
    expect(wrapper.text()).toContain('Подача через ЭТП');
    expect(wrapper.text()).toContain('new@example.test');
    expect(wrapper.text()).toContain('Новый филиал');
  });

  it('does not offer skip for a new lead', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    expect(wrapper.text()).not.toContain('Не менять клиента');
  });

  it('switches the suggestion after AI identifies maintenance and keeps a manual choice', async () => {
    savedPreview.mockResolvedValueOnce({
      ...preview,
      suggested_scenario: preview.current_scenario,
    });
    analyzedPreview.mockResolvedValue({
      ...preview, work_summary: 'Техническое обслуживание кондиционеров', analysis_source: 'ai',
    });
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    const select = wrapper.get<HTMLSelectElement>('select[aria-label="Сценарий заказа"]');
    expect(select.element.value).toBe('sales_installation:turnkey');
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await flushPromises();
    expect(select.element.value).toBe('maintenance:maintenance');
    await wrapper.findAll('input[type="checkbox"]').at(-1)!.setValue(true);
    await wrapper.get('button.btn-mini').trigger('click'); await flushPromises();
    expect(sourceApi.apply).toHaveBeenCalledWith(41, expect.objectContaining({
      workflow_type: 'maintenance', service_type: 'maintenance',
    }));

    await select.setValue('service_work:');
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await flushPromises();
    expect(select.element.value).toBe('service_work:');
  });

  it('keeps the current scenario when reviewing an existing order', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'negotiation' } });
    await flushPromises();
    expect(wrapper.get<HTMLSelectElement>('select[aria-label="Сценарий заказа"]').element.value)
      .toBe('sales_installation:turnkey');
    expect(wrapper.text()).toContain('По смыслу работ предложено: Обслуживание');
  });

  it('requires a scenario if the source and AI cannot identify one', async () => {
    savedPreview.mockResolvedValueOnce({ ...preview, suggested_scenario: null });
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    expect(wrapper.get<HTMLSelectElement>('select[aria-label="Сценарий заказа"]').element.value).toBe('');
    expect(wrapper.get('button.btn-mini').attributes('disabled')).toBeDefined();
    expect(wrapper.get('#tender-apply-blocker').text()).toBe('Выберите сценарий заказа.');
  });

  it('keeps the source document visible if scenario options cannot load', async () => {
    scenariosApi.getManagerOrderScenarios.mockRejectedValueOnce(new Error('unavailable'));
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    expect(wrapper.text()).toContain('ТЗ.pdf');
    expect(wrapper.text()).toContain('Не удалось загрузить сценарии заказов');
    expect(wrapper.get('button.btn-mini').attributes('disabled')).toBeDefined();
  });

  it('lets the manager correct equipment and add a missed site before applying', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    expect(wrapper.text()).toContain('УНП · Текст документа');
    await wrapper.get('input[aria-label="Количество объекта 1, строка 1"]').setValue('6');
    await wrapper.findAll('button').find((button) => button.text() === 'Добавить объект')!.trigger('click');
    await wrapper.get('input[aria-label="Адрес объекта 2"]').setValue('Шумилино, Короткина, 10');
    await wrapper.findAll('button').filter((button) => button.text() === 'Добавить оборудование').at(-1)!.trigger('click');
    await wrapper.get('input[aria-label="Бренд объекта 2, строка 1"]').setValue('General Climate');
    await wrapper.get('input[aria-label="Модель объекта 2, строка 1"]').setValue('A2');
    await wrapper.get('input[aria-label="Количество объекта 2, строка 1"]').setValue('2');
    await wrapper.findAll('input[type="checkbox"]').at(-1)!.setValue(true);
    await wrapper.get('button.btn-mini').trigger('click'); await flushPromises();
    expect(sourceApi.apply).toHaveBeenCalledWith(41, expect.objectContaining({
      objects: [
        { address: 'Минск, Ленина, 1', equipment: [{ brand: 'Daikin', model: 'A1', quantity: 6 }] },
        { address: 'Шумилино, Короткина, 10', equipment: [{ brand: 'General Climate', model: 'A2', quantity: 2 }] },
      ],
    }));
  });

  it('keeps the review visible when document analysis fails', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await flushPromises();
    expect(sourceApi.analyze).toHaveBeenCalledExactlyOnceWith(41, 3, ['doc-1'], true);
    expect(wrapper.text()).toContain('AI unavailable');
    expect(wrapper.text()).toContain('ТЗ.pdf');
    expect(wrapper.find('input[placeholder="Название или имя"]').exists()).toBe(true);
  });

  it('explains which edits rereading will replace before starting again', async () => {
    analyzedPreview.mockResolvedValueOnce(preview);
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    const work = wrapper.get<HTMLTextAreaElement>('textarea[placeholder="Состав работ"]');
    await work.setValue('Уточнённые работы');
    const reread = wrapper.get('[data-testid="reread-tender-documents"]');
    await reread.trigger('click');
    expect(reread.text()).toBe('Заменить черновик из ТЗ');
    expect(wrapper.text()).toContain('заменит ваши правки');
    expect(sourceApi.analyze).not.toHaveBeenCalled();
    expect(work.element.value).toBe('Уточнённые работы');
    await reread.trigger('click');
    await flushPromises();
    expect(sourceApi.analyze).toHaveBeenCalledExactlyOnceWith(41, 4, ['doc-1'], true);
    expect(work.element.value).toBe(preview.work_summary);
  });

  it('explains exact prefill only for sales and forwards added lines and warnings', async () => {
    const equipmentPrefill = {
      proposal_id: 5,
      added: [{ model: 'A1', quantity: 2, product_id: 7, message: 'A1 × 2: добавлено в черновик.' }],
      skipped: [{ model: 'A2', reason: 'insufficient_stock', message: 'A2: требуется 2, доступно 1.' }],
      warnings: ['A2: требуется 2, доступно 1.'],
    };
    sourceApi.apply.mockResolvedValueOnce({ order_id: 41, customer_id: 9, attachment_ids: [], applied_fields: ['proposal_equipment'], equipment_prefill: equipmentPrefill });
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'negotiation' } });
    await flushPromises();
    expect(wrapper.text()).toContain('единственным точным совпадением и достаточным наличием');
    expect(wrapper.text()).toContain('Монтаж добавляется отдельно');
    await wrapper.findAll('input[type="checkbox"]').at(-1)!.setValue(true);
    await wrapper.get('button.btn-mini').trigger('click'); await flushPromises();
    await flushPromises();
    expect(wrapper.emitted('applied')?.[0]?.[0]).toEqual(expect.objectContaining({ equipmentPrefill }));
    await wrapper.get('select[aria-label="Сценарий заказа"]').setValue('maintenance:maintenance');
    expect(wrapper.text()).not.toContain('единственным точным совпадением и достаточным наличием');
  });

  it('shows saved pending equipment when the source review is reopened', async () => {
    savedPreview.mockResolvedValueOnce({ ...preview, equipment_prefill: {
      proposal_id: 5, added: [],
      skipped: [{ model: 'A2', reason: 'insufficient_stock', message: 'A2: требуется 2, доступно 1; уточните поставку.' }],
      warnings: ['A2: требуется 2, доступно 1; уточните поставку.', 'A1: закупочная стоимость неизвестна.'],
    } });
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41 } });
    await flushPromises();
    expect(wrapper.get('[aria-label="Результат переноса оборудования"]').text())
      .toContain('A2: требуется 2, доступно 1; уточните поставку.');
    expect(wrapper.get('[aria-label="Результат переноса оборудования"]').text())
      .toContain('A1: закупочная стоимость неизвестна.');
  });

  it('preserves equipment with no address and downloads source originals through authenticated fetch', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    await wrapper.get('input[aria-label="Адрес объекта 1"]').setValue('');
    await wrapper.findAll('button').find((button) => button.text() === 'ТЗ.pdf')!.trigger('click'); await flushPromises();
    expect(sourceApi.downloadOriginal).toHaveBeenCalledWith(41, 'doc-1', 'ТЗ.pdf', expect.any(Function));
    expect(wrapper.find('a[href*="source-documents"]').exists()).toBe(false);
    await wrapper.findAll('input[type="checkbox"]').at(-1)!.setValue(true);
    await wrapper.get('button.btn-mini').trigger('click'); await flushPromises();
    expect(sourceApi.apply).toHaveBeenCalledWith(41, expect.objectContaining({ objects: [{ address: '', equipment: [{ brand: 'Daikin', model: 'A1', quantity: 2 }] }] }));
  });

  it('awaits flush and reload hooks and leaves a rejected action lock alone', async () => {
    const beforeApply = vi.fn().mockResolvedValue(false); const afterApply = vi.fn().mockResolvedValue(true); const endApply = vi.fn();
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead', beforeApply, afterApply, endApply } });
    await flushPromises(); await wrapper.findAll('input[type="checkbox"]').at(-1)!.setValue(true);
    await wrapper.get('button.btn-mini').trigger('click'); await flushPromises();
    expect(sourceApi.apply).not.toHaveBeenCalled(); expect(endApply).not.toHaveBeenCalled();
    beforeApply.mockResolvedValue(true);
    let complete!: (value: boolean) => void; afterApply.mockReturnValue(new Promise<boolean>((resolve) => { complete = resolve; }));
    await wrapper.get('button.btn-mini').trigger('click'); await flushPromises();
    expect(wrapper.emitted('applied')).toBeUndefined(); expect(wrapper.get('button[aria-label="Закрыть"]').attributes('disabled')).toBeDefined();
    complete(true); await flushPromises();
    expect(wrapper.emitted('applied')).toHaveLength(1); expect(endApply).toHaveBeenCalledTimes(1);
  });

  it('drops source previews and AI responses belonging to a previous order', async () => {
    let oldPreview!: (value: typeof preview) => void;
    savedPreview.mockReturnValueOnce(new Promise((resolve) => { oldPreview = resolve; }));
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41 } });
    await flushPromises(); await wrapper.setProps({ orderId: 42 }); await flushPromises();
    oldPreview({ ...preview, title: 'Старая заявка' }); await flushPromises();
    expect(wrapper.text()).not.toContain('Старая заявка');
    let oldAnalysis!: (value: typeof preview) => void;
    analyzedPreview.mockReturnValueOnce(new Promise((resolve) => { oldAnalysis = resolve; }));
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await wrapper.get('[data-testid="reread-tender-documents"]').trigger('click');
    await flushPromises(); await wrapper.setProps({ orderId: 43 }); await flushPromises();
    oldAnalysis({ ...preview, work_summary: 'Старый результат ИИ' }); await flushPromises();
    expect(wrapper.get<HTMLTextAreaElement>('textarea[placeholder="Состав работ"]').element.value).toBe(preview.work_summary);
  });

  it('opens the saved shared study, restores a partial form after unmount, and never starts a new job', async () => {
    const props = { open: true, orderId: 41, leadStatus: 'new_lead' };
    const study = { order_id: 41, summary: { status: 'completed' } };
    sourceApi.draft.mockResolvedValueOnce({ order_id: 41, version: 7, preview, status: 'ready', study });
    const first = mount(LeadSourceReviewModal, { props });
    await flushPromises();
    expect(first.get('[data-testid="study"]').text()).toBe('completed');
    await first.get('[placeholder="Состав работ"]').setValue('Вручную');
    await first.get('[placeholder="УНП"]').setValue('123');
    await first.get('[placeholder="Email"]').setValue('');
    await first.get('[aria-label="Сценарий заказа"]').setValue('service_work:');
    await first.get('[aria-label="Вложить ТЗ.pdf"]').setValue(false);
    await first.get('[aria-label="Закрыть"]').trigger('click'); await flushPromises();
    expect(first.emitted('close')).toHaveLength(1);
    expect(sourceApi.save).toHaveBeenCalledExactlyOnceWith(41, 7, expect.objectContaining({
      work_summary: 'Вручную', scenario_key: 'service_work:', scenario_changed: true, document_ids: [],
      edited_fields: expect.arrayContaining(['customer.inn', 'customer.email', 'work_summary']),
    }));
    first.unmount();
    sourceApi.draft.mockResolvedValueOnce({ order_id: 41, version: 8, preview, status: 'ready', values: sourceApi.save.mock.calls[0]![2], study });
    const again = mount(LeadSourceReviewModal, { props });
    await flushPromises();
    expect(again.get<HTMLInputElement>('[placeholder="УНП"]').element.value).toBe('123');
    expect(again.get<HTMLInputElement>('[placeholder="Email"]').element.value).toBe('');
    expect(again.get<HTMLSelectElement>('[aria-label="Сценарий заказа"]').element.value).toBe('service_work:');
    expect(again.get<HTMLInputElement>('[aria-label="Вложить ТЗ.pdf"]').element.checked).toBe(false);
    expect(again.text()).toContain('Вручную');
    expect(again.text()).toContain('Сохранено');
    expect(sourceApi.draft).toHaveBeenCalledTimes(2);
    for (const action of ['preview', 'prepare', 'analyze', 'apply', 'downloadOriginal'] as const) {
      expect(sourceApi[action]).not.toHaveBeenCalled();
    }
    expect(sourceApi.save).toHaveBeenCalledTimes(1);
  });

  it('prepares an initial preview once without an AI job', async () => {
    sourceApi.draft.mockResolvedValueOnce({ order_id: 41, version: 0, status: 'new' });
    sourceApi.prepare.mockResolvedValueOnce({ order_id: 41, version: 1, status: 'ready', preview });
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41 } });
    await flushPromises();
    expect(sourceApi.prepare).toHaveBeenCalledExactlyOnceWith(41);
    expect(sourceApi.analyze).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain(preview.work_summary);
  });

  it('serializes autosave and uses the latest version for explicit CRM apply', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    let finish!: (value: unknown) => void;
    sourceApi.save.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    await wrapper.get('[placeholder="Состав работ"]').setValue('Первая');
    await vi.advanceTimersByTimeAsync(500);
    expect(wrapper.text()).toContain('Сохраняем');
    await wrapper.get('[placeholder="Состав работ"]').setValue('Вторая');
    await wrapper.get('button.btn-mini').trigger('click'); await flushPromises();
    expect(sourceApi.save).toHaveBeenCalledTimes(1);
    expect(sourceApi.apply).not.toHaveBeenCalled();
    finish({ order_id: 41, version: 4 });
    await flushPromises();
    expect(sourceApi.save).toHaveBeenLastCalledWith(41, 4, expect.objectContaining({ work_summary: 'Вторая' }));
    expect(sourceApi.apply).toHaveBeenCalledExactlyOnceWith(41, expect.objectContaining({
      expected_draft_version: 5, work_summary: 'Вторая',
    }));
  });

  it('retains the unsaved copy on conflict and never overwrites the other tab', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    sourceApi.save.mockRejectedValueOnce({ status: 409 });
    await wrapper.get('[placeholder="Состав работ"]').setValue('Скопировать меня');
    await wrapper.get('[aria-label="Закрыть"]').trigger('click'); await flushPromises();
    expect(await canNavigateAway()).toBe(false);
    expect(wrapper.emitted('close')).toBeUndefined();
    expect(wrapper.text()).toContain('Черновик уже изменён');
    expect(wrapper.text()).toContain('Скопировать меня');
    expect(wrapper.get('button.btn-mini').attributes('disabled')).toBeDefined();
    savedPreview.mockResolvedValueOnce({ ...preview, work_summary: 'Правки из второй вкладки' });
    await wrapper.findAll('button').find((b) => b.text().startsWith('Отбросить'))!.trigger('click');
    await flushPromises();
    expect(wrapper.text()).toContain('Правки из второй вкладки');
    expect(sourceApi.save).toHaveBeenCalledTimes(1);
    expect(sourceApi.apply).not.toHaveBeenCalled();
  });

  it('keeps the original-file conflict visible separately from unsaved edits', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41, leadStatus: 'new_lead' } });
    await flushPromises();
    sourceApi.apply.mockRejectedValueOnce({ status: 409, body: { detail: 'Оригинал отличается от проверенного.' } });
    await wrapper.get('button.btn-mini').trigger('click'); await flushPromises();
    expect(wrapper.text()).toContain('Оригинал отличается от проверенного.');
    expect(wrapper.text()).not.toContain('Отбросить мои правки');
    expect(wrapper.emitted('applied')).toBeUndefined();
  });

  it('drops the private report immediately if the server refuses a save', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41 } });
    await flushPromises();
    sourceApi.save.mockRejectedValueOnce({ status: 403 });
    await wrapper.get('[placeholder="Состав работ"]').setValue('Сведения владельца');
    await wrapper.get('[aria-label="Закрыть"]').trigger('click'); await flushPromises();
    expect(wrapper.emitted('denied')).toHaveLength(1);
    expect(wrapper.text()).not.toContain('Сведения владельца');
    expect(wrapper.text()).not.toContain(preview.customer.name);
    expect(wrapper.find('[data-testid="study"]').exists()).toBe(false);
  });

  it('retries failed writes explicitly and leaves the CRM alone', async () => {
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41 } });
    await flushPromises();
    sourceApi.save.mockRejectedValueOnce(new Error('offline'));
    await wrapper.get('[placeholder="Состав работ"]').setValue('Повторить');
    expect(await canNavigateAway()).toBe(false);
    expect(wrapper.text()).toContain('Не удалось сохранить');
    await wrapper.findAll('button').find((b) => b.text() === 'Повторить сохранение')!.trigger('click');
    await flushPromises();
    expect(wrapper.text()).toContain('Сохранено');
    expect(await canNavigateAway()).toBe(true);
    expect(sourceApi.save).toHaveBeenCalledTimes(2);
    expect(sourceApi.apply).not.toHaveBeenCalled();
  });

  it('polls a running job on reopen and recovers a lost start response with reads only', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    const running = { order_id: 41, version: 6, status: 'analyzing', preview };
    sourceApi.draft.mockResolvedValueOnce(running);
    const wrapper = mount(LeadSourceReviewModal, { props: { open: true, orderId: 41 } });
    await flushPromises();
    expect(wrapper.text()).toContain('Можно закрыть форму');
    await vi.advanceTimersByTimeAsync(2600);
    expect(sourceApi.draft).toHaveBeenCalledTimes(2);
    expect(sourceApi.analyze).not.toHaveBeenCalled();
    const button = wrapper.get('[data-testid="reread-tender-documents"]');
    await button.trigger('click');
    await button.trigger('click');
    await flushPromises();
    expect(wrapper.text()).toContain('Автоматического повтора не будет');
    expect(button.attributes('disabled')).toBeDefined();
    sourceApi.draft.mockResolvedValueOnce(running);
    await wrapper.findAll('button').find((b) => b.text() === 'Проверить состояние')!.trigger('click');
    await flushPromises();
    await vi.advanceTimersByTimeAsync(2600);
    expect(sourceApi.draft).toHaveBeenCalledTimes(4);
    expect(sourceApi.analyze).toHaveBeenCalledTimes(1);
  });

  it('clears private results when access is revoked and never requests owner data as staff', async () => {
    const props = { open: true, orderId: 41, leadStatus: 'new_lead' };
    const wrapper = mount(LeadSourceReviewModal, { props });
    await flushPromises();
    expect(wrapper.text()).toContain(preview.work_summary);
    managerSession.auth.value = { ...owner, is_platform_owner: false };
    await flushPromises();
    expect(wrapper.text()).not.toContain(preview.work_summary);
    expect(wrapper.emitted('close')).toHaveLength(1);
    const other = mount(LeadSourceReviewModal, { props });
    await flushPromises();
    expect(sourceApi.preview).toHaveBeenCalledExactlyOnceWith(41);
    expect(sourceApi.draft).toHaveBeenCalledTimes(1);
    expect(other.find('[data-testid="reread-tender-documents"]').exists()).toBe(false);
    await other.get('button.btn-mini').trigger('click'); await flushPromises();
    expect(sourceApi.apply.mock.calls[0]![1]).not.toHaveProperty('expected_draft_version');
  });
});
