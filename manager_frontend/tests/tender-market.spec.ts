import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ManagerTenderModuleService } from '../src/client';
import { isManagerPathAllowed, MANAGER_CAPABILITY } from '../src/manager-capabilities';
import TenderMarketView from '../src/views/TenderMarketView.vue';

describe('Tender market', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.history.replaceState({}, '', '/');
  });

  it('requires the selected company module for the Manager route', () => {
    expect(isManagerPathAllowed({ capabilities: [MANAGER_CAPABILITY.crmManage] }, '/manager/tenders')).toBe(false);
    expect(isManagerPathAllowed({ capabilities: [MANAGER_CAPABILITY.tenderMarket] }, '/manager/tenders')).toBe(true);
  });

  it('paginates the selected profile and starts a fresh scan when switching to review', async () => {
    const load = vi.spyOn(ManagerTenderModuleService, 'listManagerTenderMarket')
      .mockResolvedValueOnce({
        items: [{ id: 699, title: 'Перенос кондиционера', source: 'goszakupki_by',
          source_url: 'https://goszakupki.by/single-source/view/3876716', profiles: [] }],
        next_before_id: 699, settings_version: 2, profile_names: ['Все HVAC'],
      })
      .mockResolvedValue({ items: [], settings_version: 2, profile_names: ['Все HVAC'] });
    const page = mount(TenderMarketView);
    await flushPromises();
    expect(page.get('a').attributes('href')).toBe('https://goszakupki.by/single-source/view/3876716');
    await page.findAll('button').find((button) => button.text() === 'Следующие публикации')!.trigger('click');
    await flushPromises();
    expect(load).toHaveBeenNthCalledWith(2, 'match', undefined, 699, 2);
    await page.findAll('button').find((button) => button.text() === 'На проверке')!.trigger('click');
    await flushPromises();
    expect(load).toHaveBeenNthCalledWith(3, 'review', undefined, undefined, undefined);
    expect(page.text()).not.toContain('Перенос кондиционера');
    page.unmount();
  });

  it('distinguishes source searches, a complete sweep and scoped inbox health in Minsk time', async () => {
    vi.spyOn(ManagerTenderModuleService, 'listManagerTenderMarket').mockResolvedValue({
      items: [], settings_version: 1, profile_names: [],
      source_health: [
        { source: 'goszakupki_by', state: 'blocked', last_success_at: '2026-12-17T09:10:00Z' },
        { source: 'gias_by', state: 'ok', last_success_at: '2026-12-17T10:27:00Z' },
        { source: 'icetrade_by', state: 'failed' },
        { source: 'butb_by', state: 'stale' },
      ],
      last_sync_at: '2026-12-17T11:00:00Z', syncing: true, sync_failing: true,
      import_health: { last_success_at: '2026-12-16T21:15:00Z', failing: true },
    });
    const page = mount(TenderMarketView);
    await flushPromises();
    const status = page.get('section[aria-label="Обновление тендеров"]');
    const sources = status.findAll('dl > div').map((entry) => entry.text());
    expect(sources[0]).toMatch(/Госзакупки.*12:10.*Доступ заблокирован/);
    expect(sources[1]).toMatch(/ГИАС.*13:27/);
    expect(sources[2]).toMatch(/ICETRADE.*Нет данных.*Ошибка поиска/);
    expect(sources[3]).toMatch(/БУТБ.*Данные устарели/);
    expect(status.text()).toMatch(/Последний полный обход.*14:00/);
    expect(status.text()).toContain('Не удалось обновить ленту');
    expect(status.text()).not.toContain('Идёт обновление ленты');
    expect(status.text()).toMatch(/импорт во входящие.*00:15.*Ошибка импорта/);
    expect(status.text()).toContain('Время по Минску');
    page.unmount();
  });

  it('shows no inbox status when the server omits it and handles missing source history', async () => {
    vi.spyOn(ManagerTenderModuleService, 'listManagerTenderMarket').mockResolvedValue({
      items: [], settings_version: 1, profile_names: [],
      source_health: [{ source: 'goszakupki_by', state: 'unknown', last_success_at: null }],
      syncing: true,
    });
    const page = mount(TenderMarketView);
    await flushPromises();
    expect(page.text()).toContain('Состояние неизвестно');
    expect(page.text()).toContain('Идёт обновление ленты');
    expect(page.text()).not.toContain('полный обход');
    expect(page.text()).not.toContain('во входящие');
    page.unmount();
  });

  it('keeps archive pagination scoped to the profile and never opens a publication, CRM or documents', async () => {
    window.history.replaceState({}, '', '/manager/tenders/?profile=HVAC&show=archive');
    const load = vi.spyOn(ManagerTenderModuleService, 'listManagerTenderMarket').mockResolvedValue({
      items: [{ id: 45, source: 'goszakupki_by', title: 'Монтаж кондиционеров',
        deadline_at: '2026-12-14T20:59:00Z', source_url: 'https://goszakupki.by/single-source/view/45',
        profiles: [], crm_link: { kind: 'order', id: 754 } }],
      settings_version: 3, profile_names: ['HVAC'], next_before_id: 45,
    });
    const page = mount(TenderMarketView);
    await flushPromises();
    const button = (text: string) => page.findAll('button').find((item) => item.text() === text)!;
    expect(load).toHaveBeenLastCalledWith('archive', 'HVAC', undefined, undefined);
    expect(button('Архив').attributes('aria-pressed')).toBe('true');
    expect(page.get('li').text()).toMatch(/Монтаж кондиционеров.*Срок истёк.*23:59/);
    expect(page.find('li a, li button').exists()).toBe(false);
    load.mockResolvedValueOnce({ items: [], settings_version: 3, profile_names: ['HVAC'] });
    await button('Следующие публикации').trigger('click');
    await flushPromises();
    expect(load).toHaveBeenLastCalledWith('archive', 'HVAC', 45, 3);
    await button('Подходят').trigger('click');
    await flushPromises();
    expect(load).toHaveBeenLastCalledWith('match', 'HVAC', undefined, undefined);
    expect(window.location.search).toBe('?profile=HVAC');
    expect(page.findAll('li a')).toHaveLength(2);
    expect(page.get('li button').text()).toBe('ТЗ и оригиналы');
    await button('Архив').trigger('click');
    await flushPromises();
    expect(window.location.search).toContain('show=archive');
    expect(load).toHaveBeenLastCalledWith('archive', 'HVAC', undefined, undefined);
    expect(page.find('li a, li button').exists()).toBe(false);
    page.unmount();
  });
});
