import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CancelablePromise, ManagerOrdersService, type TenderStudyState, type TenderStudyDraftResponse, type ManagerOrderSourcePreview, type ManagerTenderEvidenceJob } from '../src/client';
import TenderStudy from '../src/components/leads/TenderStudy.vue';
import LeadInboxCard from '../src/components/leads/LeadInboxCard.vue';
import { leadInboxApi, type InboxItem } from '../src/services/lead-inbox';
import { managerSession } from '../src/services/manager-session';
import * as source from '../src/services/order-source-review';

const owner = {
  status: 'active', username: 'test', tenant_id: 1, storefront_id: 1,
  is_platform_owner: true, is_system_tenant: true,
};
const item: InboxItem = {
  id: 42, entity_kind: 'order', source: 'belzakupki', status: 'new_lead', title: 'Монтаж',
  is_new: true, is_read: false, created_at: '2026-12-21T11:00:00Z',
};
const preview = (count = 1, complete = true): ManagerOrderSourcePreview => ({
  order_id: 42, source_code: 'goszakupki_by', external_id: 'p', customer: {},
  document_inventory_complete: complete,
  documents: Array.from({ length: count }, (_, i) => ({ id: String(i), name: `ТЗ-${i}.pdf`, download_url: 'private' })),
});
const ready: ManagerTenderEvidenceJob = {
  job_id: 'j', status: 'completed', processed: 1, total: 1,
  report: {
    documents: [{ filename: 'ТЗ-0.pdf', document_id: '0', status: 'complete', origin: 'source' }],
    document_coverage_complete: true, unselected_count: 0, analysis_status: 'completed',
    findings: [{ kind: 'work_scope', value: 'Сервис двух кондиционеров', confidence: 'high',
      evidence: { document_id: '0', filename: 'ТЗ-0.pdf', quote: 'Обслужить 2 кондиционера', start: 0, end: 25 } }],
  },
};
const saved = (extra: Partial<TenderStudyState> = {}): TenderStudyState => ({
  order_id: 42, documents: preview().documents, document_inventory_complete: true, job: ready,
  summary: { status: 'completed', checked_at: '2026-12-21T11:00:00Z', headline: 'Сервис двух кондиционеров', processed: 1, total: 1 },
  report: ready.report, ...extra,
});
const prepared = (data = preview()) => result<TenderStudyDraftResponse>({ order_id: 42, version: 1, status: 'ready', preview: data });
function result<T>(value: T) {
  return new CancelablePromise<T>(resolve => resolve(value));
}
function mountCard(fields: Partial<InboxItem> = {}) {
  return mount(LeadInboxCard, { props: { item: { ...item, ...fields } } });
}
const study = '[aria-label="Оригиналы закупки"]';
const trigger = `${study} button[aria-controls]`;

describe('Изучение оригиналов во входящих', () => {
  beforeEach(() => {
    managerSession.auth.value = owner;
    vi.spyOn(ManagerOrdersService, 'getManagerOrderTenderStudy')
      .mockReturnValueOnce(result<TenderStudyState>({ order_id: 42 })).mockReturnValue(result(saved()));
    vi.spyOn(ManagerOrdersService, 'prepareManagerOrderTenderDraft').mockReturnValue(prepared());
    vi.spyOn(ManagerOrdersService, 'getManagerOrderSourcePreview').mockReturnValue(result(preview()));
    vi.spyOn(ManagerOrdersService, 'startManagerOrderSourceEvidenceJob').mockReturnValue(result(ready));
    vi.spyOn(source, 'downloadSourceOriginal').mockResolvedValue();
  });
  afterEach(() => {
    vi.useRealTimers();
    managerSession.auth.value = null;
    vi.restoreAllMocks();
  });

  it.each([
    [null, false, 'Количество файлов неизвестно'],
    [0, false, 'Количество файлов неизвестно'],
    [0, true, 'Документов нет'],
    [3, true, 'Файлов на площадке · 3'],
    [4, false, 'Файлов на площадке · не менее 4'],
  ] as const)('shows snapshot %s (complete %s) separately from private attachments', async (count, complete, expected) => {
    const card = mountCard({ tender: { document_count: count, document_inventory_complete: complete }, attachment_count: 2 });
    await flushPromises();
    expect(card.get(study).text()).toContain(expected);
    expect(card.get('.facts').text()).toContain('Вложено в заявку · 2');
    expect(card.get(trigger).text()).toBe(count === 0 && complete ? 'Открыть перечень' : 'Изучить документы');
    expect(ManagerOrdersService.getManagerOrderTenderStudy).not.toHaveBeenCalled();
    expect(ManagerOrdersService.prepareManagerOrderTenderDraft).not.toHaveBeenCalled();
    expect(ManagerOrdersService.getManagerOrderSourcePreview).not.toHaveBeenCalled();
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).not.toHaveBeenCalled();
    expect(source.downloadSourceOriginal).not.toHaveBeenCalled();
    card.unmount();
  });

  it('opens a legacy tender in one click with no read mark, CRM write or automatic browser download', async () => {
    const detail = vi.spyOn(leadInboxApi, 'detail');
    const read = vi.spyOn(leadInboxApi, 'read');
    const apply = vi.spyOn(source.orderSourceReviewApi, 'apply');
    const card = mountCard();
    await card.get(trigger).trigger('click');
    await flushPromises();
    expect(ManagerOrdersService.prepareManagerOrderTenderDraft).toHaveBeenCalledExactlyOnceWith(42);
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).toHaveBeenCalledExactlyOnceWith(42, { document_ids: ['0'], request_id: expect.any(String) });
    expect(card.get(study).text()).toContain('Файлов на площадке · 1');
    expect(card.get('dd summary').text()).toBe('Сервис двух кондиционеров');
    expect(card.get('blockquote').text()).toContain('Обслужить 2 кондиционера');
    expect(source.downloadSourceOriginal).not.toHaveBeenCalled();
    await card.findAll('button').find(button => button.text() === 'ТЗ-0.pdf')!.trigger('click');
    expect(source.downloadSourceOriginal).toHaveBeenCalledExactlyOnceWith(42, '0', 'ТЗ-0.pdf', expect.any(Function));
    await card.get(trigger).trigger('click');
    await card.get(trigger).trigger('click');
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).toHaveBeenCalledTimes(1);
    expect(detail).not.toHaveBeenCalled();
    expect(read).not.toHaveBeenCalled();
    expect(apply).not.toHaveBeenCalled();
    expect(card.emitted('qualify')).toBeUndefined();
    card.unmount();
  });

  it('keeps unconfirmed, empty and failed inventories distinct and supports retry', async () => {
    vi.mocked(ManagerOrdersService.prepareManagerOrderTenderDraft)
      .mockReturnValueOnce(new CancelablePromise((_, reject) => reject(new Error('Источник недоступен'))))
      .mockReturnValueOnce(prepared(preview(0, false)));
    vi.spyOn(ManagerOrdersService, 'checkManagerOrderTenderChanges').mockReturnValue(result({
      order_id: 42, document_inventory_complete: true, documents: [], summary: { status: 'empty' as const },
    }));
    const card = mountCard();
    await card.get(trigger).trigger('click');
    await flushPromises();
    expect(card.get('[role="alert"]').text()).toContain('Источник недоступен');
    for (const text of ['Перечень файлов не подтверждён', 'На площадке нет приложенных файлов']) {
      await card.findAll('button').find(button => button.text() === 'Обновить перечень')!.trigger('click');
      await flushPromises();
      expect(card.get(study).text()).toContain(text);
    }
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).not.toHaveBeenCalled();
    card.unmount();
  });

  it.each([{ is_platform_owner: false }, { is_system_tenant: false }, { demo_read_only: true }])(
    'keeps downloads available without posting an unauthorized analysis %j', async permissions => {
      managerSession.auth.value = { ...owner, ...permissions };
      const card = mountCard();
      await card.get(trigger).trigger('click');
      await flushPromises();
      expect(card.get(study).text()).toContain('ТЗ-0.pdf');
      expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).not.toHaveBeenCalled();
      card.unmount();
    },
  );

  it('bounds reading to eight files and keeps the file list when the queue is full', async () => {
    vi.mocked(ManagerOrdersService.prepareManagerOrderTenderDraft).mockReturnValue(prepared(preview(9)));
    vi.mocked(ManagerOrdersService.startManagerOrderSourceEvidenceJob).mockReturnValue(
      new CancelablePromise((_, reject) => reject({ body: { detail: 'Очередь заполнена' } })),
    );
    const card = mountCard();
    await card.get(trigger).trigger('click');
    await flushPromises();
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).toHaveBeenCalledExactlyOnceWith(42, {
      request_id: expect.any(String), document_ids: ['0', '1', '2', '3', '4', '5', '6', '7'],
    });
    expect(card.get('[role="alert"]').text()).toContain('Очередь заполнена');
    expect(card.get(study).text()).toContain('ТЗ-8.pdf');
    card.unmount();
  });

  it('does not count ambiguous document IDs and can retry the inventory', async () => {
    const duplicate = preview(2);
    duplicate.documents!.forEach(file => { file.id = 'a'; });
    vi.mocked(ManagerOrdersService.prepareManagerOrderTenderDraft).mockReturnValueOnce(prepared(duplicate));
    const card = mountCard({ tender: { document_count: 2, document_inventory_complete: true } });
    await card.get(trigger).trigger('click');
    await flushPromises();
    expect(card.get(study).text()).toContain('Количество файлов неизвестно');
    expect(card.get('[role="alert"]').text()).toContain('Не удалось однозначно определить файлы');
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).not.toHaveBeenCalled();
    await card.findAll('button').find(button => button.text() === 'Обновить перечень')!.trigger('click');
    await flushPromises();
    expect(card.get(study).text()).toContain('Файлов на площадке · 1');
    card.unmount();
  });

  it.each([{ source: 'gias_by' }, { url: 'https://example.test/other' }, { document_count: 2 },
    { document_inventory_complete: false }])('drops the old report when the same order changes %j', async change => {
    const tender = { source: 'goszakupki_by', url: 'https://example.test/1', document_count: 1, document_inventory_complete: true };
    const card = mountCard({ tender });
    await card.get(trigger).trigger('click');
    await flushPromises();
    await card.setProps({ item: { ...item, tender: { ...tender }, is_read: true } });
    expect(card.get('dd summary').text()).toBe('Сервис двух кондиционеров');
    await card.setProps({ item: { ...item, tender: { ...tender, ...change } } });
    expect(card.find('dd').exists()).toBe(false);
    expect(card.get(trigger).attributes('aria-expanded')).toBe('false');
    expect(ManagerOrdersService.prepareManagerOrderTenderDraft).toHaveBeenCalledTimes(1);
    card.unmount();
  });

  it.each(['local_evidence_only', 'not_requested'] as const)('offers retry after full reading with %s analysis', async status => {
    vi.mocked(ManagerOrdersService.getManagerOrderTenderStudy).mockReturnValueOnce(
      result(saved({ report: { ...ready.report!, analysis_status: status }, summary: { status: 'partial' } })),
    );
    const card = mountCard();
    await card.get(trigger).trigger('click');
    await flushPromises();
    await card.findAll('button').find(button => button.text() === 'Повторить анализ')!.trigger('click');
    await flushPromises();
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).toHaveBeenCalledTimes(2);
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).toHaveBeenLastCalledWith(42, {
      document_ids: ['0'], force: true, request_id: expect.any(String),
    });
    expect(card.get(study).text()).not.toContain('Повторить анализ');
    card.unmount();
  });

  it('checks a partial inventory again without requesting unauthorized analysis', async () => {
    managerSession.auth.value = { ...owner, is_platform_owner: false };
    vi.mocked(ManagerOrdersService.getManagerOrderSourcePreview).mockReturnValueOnce(result(preview(1, false)));
    const card = mountCard();
    await card.get(trigger).trigger('click');
    await flushPromises();
    expect(card.get(study).text()).toContain('не менее 1');
    await card.findAll('button').find(button => button.text() === 'Обновить перечень')!.trigger('click');
    await flushPromises();
    expect(ManagerOrdersService.getManagerOrderSourcePreview).toHaveBeenCalledTimes(2);
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).not.toHaveBeenCalled();
    expect(card.get(study).text()).not.toContain('Обновить перечень');
    card.unmount();
  });

  it('does not start analysis after navigation or show the action on non-tenders', async () => {
    const pending = new CancelablePromise<TenderStudyDraftResponse>(() => {});
    vi.mocked(ManagerOrdersService.prepareManagerOrderTenderDraft).mockReturnValue(pending);
    const card = mountCard();
    await card.get(trigger).trigger('click');
    await flushPromises();
    await card.setProps({ item: { ...item, source: 'site' } });
    expect(pending.isCancelled).toBe(true);
    expect(card.find(study).exists()).toBe(false);
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).not.toHaveBeenCalled();
    card.unmount();
  });

  it('opens a saved report across remounts without a preview, download or paid request, even with a stale list', async () => {
    vi.mocked(ManagerOrdersService.getManagerOrderTenderStudy).mockReset().mockReturnValue(result(saved()));
    const stale = mountCard();
    await stale.get(trigger).trigger('click');
    await flushPromises();
    expect(stale.get('blockquote').text()).toContain('Обслужить 2 кондиционера');
    stale.unmount();
    const card = mountCard({ tender: { study: saved().summary } });
    expect(card.get(trigger).text()).toBe('Открыть разбор');
    expect(card.get(study).text()).toContain('Прочитано 1 из 1');
    expect(card.get(study).text()).toContain('Сервис двух кондиционеров');
    expect(ManagerOrdersService.getManagerOrderTenderStudy).toHaveBeenCalledOnce();
    await card.get(trigger).trigger('click');
    await flushPromises();
    expect(card.find('details[open]').exists()).toBe(false);
    expect(card.get('blockquote').text()).toContain('Обслужить 2 кондиционера');
    expect(ManagerOrdersService.getManagerOrderTenderStudy).toHaveBeenCalledTimes(2);
    expect(ManagerOrdersService.prepareManagerOrderTenderDraft).not.toHaveBeenCalled();
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).not.toHaveBeenCalled();
    expect(source.downloadSourceOriginal).not.toHaveBeenCalled();
    card.unmount();
  });

  it('hides private summaries and actions in the archive', () => {
    const card = mount(LeadInboxCard, { props: { item: { ...item, tender: { study: saved().summary } }, isArchive: true } });
    expect(card.find(study).exists()).toBe(false);
    expect(card.text()).not.toContain('Сервис двух кондиционеров');
    expect(ManagerOrdersService.getManagerOrderTenderStudy).not.toHaveBeenCalled();
    card.unmount();
  });

  it('resumes a running job on initial render and preserves multiple addresses, partial reads and diagnostics', async () => {
    vi.useFakeTimers();
    const docs = preview(2).documents!;
    const places = ['Витебск', 'Минск'].map(value => ({ ...ready.report!.findings[0]!, kind: 'execution_address' as const, value }));
    vi.mocked(ManagerOrdersService.getManagerOrderTenderStudy).mockReset().mockReturnValue(result(saved({
      documents: docs, summary: { status: 'partial', total: 2, processed: 1 },
      report: { ...ready.report!, document_coverage_complete: false, findings: places, documents: [
        ...ready.report!.documents, { document_id: '1', filename: 'ТЗ-1.pdf', status: 'partial', origin: 'source', diagnostics: ['Страница 4 пропущена'] },
      ] },
    })));
    const panel = mount(TenderStudy, { props: {
      orderId: 42, expanded: true, initial: { order_id: 42, documents: docs, summary: { status: 'reading', processed: 1, total: 2 } },
    } });
    expect(panel.get('[role="status"]').text()).toContain('Читаем 1 из 2');
    expect(ManagerOrdersService.getManagerOrderTenderStudy).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(2500);
    await flushPromises();
    expect(panel.text()).toContain('Витебск');
    expect(panel.text()).toContain('Минск');
    expect(panel.text()).toContain('Чтение оригиналов неполное');
    expect(panel.text()).toContain('Страница 4 пропущена');
    expect(panel.findAll('blockquote')).toHaveLength(2);
    expect(panel.emitted('updated')).toHaveLength(1);
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).not.toHaveBeenCalled();
    panel.unmount();
  });

  it('submits the ninth document only and keeps the existing eight while work continues', async () => {
    const docs = preview(9).documents!;
    const first = docs.slice(0, 8).map(doc => ({ document_id: doc.id, filename: doc.name, origin: 'source', status: 'complete' }));
    const ids = first.map(file => file.document_id);
    vi.mocked(ManagerOrdersService.getManagerOrderTenderStudy).mockReset()
      .mockReturnValueOnce(result<TenderStudyState>({ order_id: 42, documents: docs }))
      .mockReturnValueOnce(result(saved({
        documents: docs, selected_ids: ids, summary: { status: 'partial', total: 9, processed: 8 },
        report: { ...ready.report!, document_coverage_complete: false, unselected_count: 1, documents: first },
      })));
    vi.mocked(ManagerOrdersService.startManagerOrderSourceEvidenceJob)
      .mockReturnValueOnce(result(ready))
      .mockReturnValueOnce(result<ManagerTenderEvidenceJob>({ status: 'reading', processed: 0, total: 1, job_id: 'next' }));
    const card = mountCard();
    await card.get(trigger).trigger('click');
    await flushPromises();
    expect(ManagerOrdersService.prepareManagerOrderTenderDraft).not.toHaveBeenCalled();
    expect(card.findAll('input[type=checkbox]:checked')).toHaveLength(1);
    expect(card.get('input[type=checkbox]').attributes('aria-label')).toContain('ТЗ-8.pdf');
    const next = card.findAll('button').find(button => button.text() === 'Проверить оставшиеся')!;
    await Promise.all([next.trigger('click'), next.trigger('click')]);
    await flushPromises();
    const calls = vi.mocked(ManagerOrdersService.startManagerOrderSourceEvidenceJob).mock.calls;
    expect(calls.map(call => call[1].document_ids)).toEqual([ids, ['8']]);
    expect(calls[0]![1].request_id).not.toBe(calls[1]![1].request_id);
    expect(card.get(study).text()).toContain('Читаем 0 из 1');
    expect(card.get(study).text()).toContain('Сервис двух кондиционеров');
    card.unmount();
  });

  it('recovers a lost POST via a read, not another start', async () => {
    vi.mocked(ManagerOrdersService.startManagerOrderSourceEvidenceJob).mockReturnValueOnce(
      new CancelablePromise((_, reject) => reject(new Error('Связь прервана'))),
    );
    const card = mountCard();
    await card.get(trigger).trigger('click');
    await flushPromises();
    await card.findAll('button').find(button => button.text() === 'Проверить состояние')!.trigger('click');
    await flushPromises();
    expect(card.text()).toContain('Разбор сохранён');
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).toHaveBeenCalledOnce();
    card.unmount();
  });

  it('checks changes without starting work, pins quoted downloads and rejects stale originals', async () => {
    const oldHash = 'a'.repeat(64);
    const previous = saved({ report: { ...ready.report!, documents: [{ ...ready.report!.documents[0]!, sha256: oldHash }] } });
    const check = vi.spyOn(ManagerOrdersService, 'checkManagerOrderTenderChanges').mockReturnValue(result({
      ...previous, summary: { status: 'changed' as const }, changes: ['Заменён файл ТЗ-0.pdf'],
      documents: [{ id: '0', name: 'ТЗ-0.pdf', sha256: 'b'.repeat(64) }],
    }));
    const panel = mount(TenderStudy, { props: { orderId: 42, initial: previous, expanded: true } });
    await panel.get('details button').trigger('click');
    expect(source.downloadSourceOriginal).toHaveBeenCalledWith(42, '0', 'ТЗ-0.pdf', expect.any(Function), oldHash);
    await panel.findAll('button').find(button => button.text() === 'Проверить изменения')!.trigger('click');
    await flushPromises();
    expect(check).toHaveBeenCalledExactlyOnceWith(42);
    expect(panel.text()).toContain('Заменён файл ТЗ-0.pdf');
    expect(panel.text()).toContain('Прежний оригинал недоступен');
    expect(panel.find('details button').exists()).toBe(false);
    expect(panel.get('blockquote').text()).toContain('Обслужить 2 кондиционера');
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).not.toHaveBeenCalled();
    panel.unmount();
  });

  it('requires an explicit paid retry for an uncertain previous batch even after the publication changed', async () => {
    const initial = saved({
      summary: { status: 'changed' }, pending_ids: ['0'], changes: ['Заменён файл ТЗ-0.pdf'],
      documents: [{ id: '0', name: 'ТЗ-0.pdf', sha256: 'b'.repeat(64) }],
    });
    const panel = mount(TenderStudy, { props: { orderId: 42, initial, expanded: true } });
    expect(panel.text()).toContain('Результат неизвестен');
    expect(panel.get('[role="alert"]').text()).toContain('оплачен ещё раз');
    expect(panel.text()).toContain('Сервис двух кондиционеров');
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).not.toHaveBeenCalled();
    const actions = panel.findAll('button').filter(button => button.text() === 'Запустить повторный анализ');
    expect(actions).toHaveLength(1);
    await actions[0]!.trigger('click');
    await flushPromises();
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).toHaveBeenCalledExactlyOnceWith(42, {
      document_ids: ['0'], force: true, request_id: expect.any(String),
    });
    panel.unmount();
  });

  it('preserves the prior report during outages and hides it on denied revalidation', async () => {
    vi.spyOn(ManagerOrdersService, 'checkManagerOrderTenderChanges').mockReturnValue(
      new CancelablePromise((_, reject) => reject(new Error('Площадка недоступна'))),
    );
    vi.mocked(ManagerOrdersService.getManagerOrderTenderStudy).mockReset().mockImplementation(() =>
      new CancelablePromise((_, reject) => reject({ status: 403 })),
    );
    const panel = mount(TenderStudy, { props: { orderId: 42, initial: saved(), expanded: true } });
    await panel.findAll('button').find(button => button.text() === 'Проверить изменения')!.trigger('click');
    await flushPromises();
    expect(panel.text()).toContain('Площадка недоступна');
    expect(panel.text()).toContain('Сервис двух кондиционеров');
    await panel.findAll('button').find(button => button.text() === 'Проверить состояние')!.trigger('click');
    await flushPromises();
    expect(panel.find('blockquote').exists()).toBe(false);
    expect(panel.text()).not.toContain('Сервис двух кондиционеров');
    expect(panel.emitted('denied')).toHaveLength(1);
    panel.unmount();
  });

  it.each([{ tenant_id: 2 }, { storefront_id: 2 }, { username: 'other' }, { is_platform_owner: false }])(
    'clears a private report and the list summary on scope change %j', async change => {
      const panel = mount(TenderStudy, { props: { orderId: 42, initial: saved(), tender: { study: saved().summary }, expanded: true } });
      expect(panel.text()).toContain('Сервис двух кондиционеров');
      managerSession.auth.value = { ...owner, ...change };
      await flushPromises();
      expect(panel.text()).not.toContain('Сервис двух кондиционеров');
      expect(panel.find('blockquote').exists()).toBe(false);
      panel.unmount();
    },
  );
});
