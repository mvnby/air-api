import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CancelablePromise, ManagerOrdersService, type ManagerOrderSourcePreview, type ManagerTenderEvidenceJob } from '../src/client';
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
    vi.spyOn(ManagerOrdersService, 'getManagerOrderSourcePreview').mockReturnValue(result(preview()));
    vi.spyOn(ManagerOrdersService, 'startManagerOrderSourceEvidenceJob').mockReturnValue(result(ready));
    vi.spyOn(source, 'downloadSourceOriginal').mockResolvedValue();
  });
  afterEach(() => {
    managerSession.auth.value = null;
    vi.restoreAllMocks();
  });

  it.each([
    [null, false, 'Количество файлов неизвестно'],
    [0, false, 'Количество файлов неизвестно'],
    [0, true, 'Файлов на площадке · 0'],
    [3, true, 'Файлов на площадке · 3'],
    [4, false, 'Файлов на площадке · не менее 4'],
  ] as const)('shows snapshot %s (complete %s) separately from private attachments', async (count, complete, expected) => {
    const card = mountCard({ tender: { document_count: count, document_inventory_complete: complete }, attachment_count: 2 });
    await flushPromises();
    expect(card.get(study).text()).toContain(expected);
    expect(card.get('.facts').text()).toContain('Вложения: 2');
    expect(card.get(trigger).text()).toBe('Изучить документы');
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
    expect(ManagerOrdersService.getManagerOrderSourcePreview).toHaveBeenCalledExactlyOnceWith(42);
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).toHaveBeenCalledExactlyOnceWith(42, { document_ids: ['0'] });
    expect(card.get(study).text()).toContain('Файлов на площадке · 1');
    expect(card.get('dd').text()).toBe('Сервис двух кондиционеров');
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
    vi.mocked(ManagerOrdersService.getManagerOrderSourcePreview)
      .mockReturnValueOnce(new CancelablePromise((_, reject) => reject(new Error('Источник недоступен'))))
      .mockReturnValueOnce(result(preview(0, false)))
      .mockReturnValueOnce(result(preview(0)));
    const card = mountCard();
    await card.get(trigger).trigger('click');
    await flushPromises();
    expect(card.get('[role="alert"]').text()).toContain('Источник недоступен');
    for (const text of ['Перечень файлов не подтверждён', 'На площадке нет приложенных файлов']) {
      await card.findAll('button').find(button => button.text() === 'Повторить проверку')!.trigger('click');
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
    vi.mocked(ManagerOrdersService.getManagerOrderSourcePreview).mockReturnValue(result(preview(9)));
    vi.mocked(ManagerOrdersService.startManagerOrderSourceEvidenceJob).mockReturnValue(
      new CancelablePromise((_, reject) => reject({ body: { detail: 'Очередь заполнена' } })),
    );
    const card = mountCard();
    await card.get(trigger).trigger('click');
    await flushPromises();
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).toHaveBeenCalledExactlyOnceWith(42, {
      document_ids: ['0', '1', '2', '3', '4', '5', '6', '7'],
    });
    expect(card.get('[role="alert"]').text()).toContain('Очередь заполнена');
    expect(card.get(study).text()).toContain('ТЗ-8.pdf');
    card.unmount();
  });

  it('does not start analysis after navigation or show the action on non-tenders', async () => {
    const pending = new CancelablePromise<ManagerOrderSourcePreview>(() => {});
    vi.mocked(ManagerOrdersService.getManagerOrderSourcePreview).mockReturnValue(pending);
    const card = mountCard();
    await card.get(trigger).trigger('click');
    await card.setProps({ item: { ...item, source: 'site' } });
    expect(pending.isCancelled).toBe(true);
    expect(card.find(study).exists()).toBe(false);
    expect(ManagerOrdersService.startManagerOrderSourceEvidenceJob).not.toHaveBeenCalled();
    card.unmount();
  });
});
