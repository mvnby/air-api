import { defineComponent, h } from 'vue';
import KitlaneShell from '../src/components/kitlane/KitlaneShell.vue';
import { CancelablePromise } from '../src/client/core/CancelablePromise';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import CatalogDecisionWorkspaceView from '../src/views/CatalogDecisionWorkspaceView.vue';
import CatalogDecisionFilters from '../src/components/catalog-decision/CatalogDecisionFilters.vue';
import CatalogDecisionCompareDialog from '../src/components/catalog-decision/CatalogDecisionCompareDialog.vue';
import CatalogDecisionTable from '../src/components/catalog-decision/CatalogDecisionTable.vue';
import CatalogDecisionSelectionTray from '../src/components/catalog-decision/CatalogDecisionSelectionTray.vue';
import { catalogDecisionApi } from '../src/services/catalog-decision-api';
import { catalogDecisionSelectionStorageKey, saveCatalogDecisionSelection, loadCatalogDecisionSelection } from '../src/services/catalog-decision-selection';
import { catalogDecisionUrl, readCatalogDecisionContext, orderWorkspaceUrl } from '../src/services/catalog-decision-context';
import { ManagerOrdersService, ManagerCatalogDecisionService } from '../src/client';
import { managerSession } from '../src/services/manager-session';

import { MANAGER_CAPABILITY, requiredCapabilityForManagerPath } from '../src/manager-capabilities';

describe('catalog decision workspace boundary', () => {
  it('makes the scoped workspace available to tenant managers', () => {
    expect(requiredCapabilityForManagerPath('/manager/catalog-decision'))
      .toBe(MANAGER_CAPABILITY.crmManage);
  });
});

const identity = { username: 'manager-test', tenant_id: 1, staff_user_id: 7, capabilities: ['platform.manage'] } as any;
const selectedModel = { id: 11, title: 'Console 12', heating_min_c: -30, is_published: true, public_site_url: 'https://mvn.by/product/console-12/' } as any;
const targetOrder = { id: 42, title: 'Офис', status: 'negotiation', proposals: [
  { id: 50, name: 'Основное', status: 'draft', is_selected: true },
  { id: 51, name: 'Для кабинета', status: 'draft', is_selected: false },
] } as any;
let workspace: ReturnType<typeof mount> | undefined;
const startWorkspace = async (search = '', options: { empty?: boolean; capabilities?: string[]; renderTable?: boolean; renderFilters?: boolean; inShell?: boolean } = {}) => {
  history.replaceState({}, '', `/manager/catalog-decision${search}`);
  managerSession.auth.value = options.capabilities ? { ...identity, capabilities: options.capabilities } : identity;
  vi.spyOn(catalogDecisionApi, 'list').mockResolvedValue({ items: options.empty ? [] : [selectedModel], meta: { page: 1, pages: 1, total: options.empty ? 0 : 1, limit: 40 } });
  vi.spyOn(catalogDecisionApi, 'filterOptions').mockResolvedValue({ brands: [], series: [] });
  vi.spyOn(ManagerOrdersService, 'getManagerOrderDetail').mockResolvedValue(targetOrder);
  const component = options.inShell ? defineComponent({ setup: () => () => h(KitlaneShell, { name: 'Компания', contextKey: 'test', collapsed: false, mobileOpen: false, theme: 'light' }, { default: () => h(CatalogDecisionWorkspaceView) }) }) : CatalogDecisionWorkspaceView;
  workspace = mount(component, { attachTo: document.body, global: { stubs: {
    CatalogDecisionFilters: !options.renderFilters, CatalogDecisionTable: !options.renderTable, CatalogDecisionSelectionTray: true,
    CatalogDecisionCollectionDialog: true, CatalogDecisionOrderDialog: true, CatalogDecisionQuickOrderDialog: true,
    CatalogDecisionCompareDialog: true, CatalogDecisionProductDetailsDialog: true,
  } } });
  await flushPromises();
  return workspace;
};
afterEach(() => {
  workspace?.unmount(); workspace = undefined;
  vi.restoreAllMocks(); vi.useRealTimers();
  localStorage.clear(); managerSession.auth.value = null;
  history.replaceState({}, '', '/');
});

describe('order-bound equipment selection', () => {
  it('copies the public model link in the desktop row and mobile menu without changing selection or order context', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    try {
      const wrapper = await startWorkspace('?orderId=42&proposalId=51', { renderTable: true });
      const table = wrapper.findComponent(CatalogDecisionTable);
      await table.get('tbody button[aria-pressed]').trigger('click');
      await flushPromises();
      const expectedLocation = location.pathname + location.search;
      const desktopCopy = table.get('tbody button[aria-label="Копировать ссылку на сайте"]');
      await desktopCopy.trigger('click');
      await flushPromises();
      expect(table.get('tbody [role="status"]').text()).toBe('Ссылка скопирована');

      const mobileActions = table.get('article details');
      expect(mobileActions.get('summary').text()).toBe('Действия');
      await mobileActions.get('summary').trigger('click');
      await mobileActions.get('button').trigger('click');
      await flushPromises();
      expect(writeText.mock.calls).toEqual([[selectedModel.public_site_url], [selectedModel.public_site_url]]);
      expect(wrapper.findComponent(CatalogDecisionSelectionTray).props('items')).toHaveLength(1);
      expect(location.pathname + location.search).toBe(expectedLocation);
    } finally {
      Reflect.deleteProperty(navigator, 'clipboard');
    }
  });

  it('owns one compact shell title and returns to the exact order without clearing the basket', async () => {
    const key = `${catalogDecisionSelectionStorageKey(identity)}:order-42:proposal-51`;
    saveCatalogDecisionSelection([{ id: 11, title: 'Console 12' }], key);
    const wrapper = await startWorkspace('?orderId=42&proposalId=51', { inShell: true });
    expect(wrapper.get('.kitlane-topbar').classes()).toContain('has-compact-context');
    expect(wrapper.get('.kitlane-topbar h1').text()).toBe('Подбор сплит-систем');
    expect(wrapper.findAll('h1')).toHaveLength(1);
    expect(wrapper.get('.kitlane-topbar').text()).toContain('Найдено: 1');
    expect(wrapper.get('[data-testid="catalog-decision-workspace"]').find('h1').exists()).toBe(false);
    await wrapper.get('.selection-order-return').trigger('click'); await flushPromises();
    expect(location.pathname + location.search).toBe('/manager/orders/kanban?orderId=42&proposalId=51');
    expect(loadCatalogDecisionSelection(key)).toEqual([{ id: 11, title: 'Console 12' }]);
  });

  it('round trips the exact order and proposal, retaining order list filters', () => {
    const url = catalogDecisionUrl(42, 51, '/manager/orders/kanban?view=list&status=negotiation');
    const context = readCatalogDecisionContext(new URL(url, 'https://manager.local').search);
    expect(context).toEqual({ orderId: 42, proposalId: 51, returnTo: '/manager/orders/kanban?view=list&status=negotiation&orderId=42&proposalId=51' });
    expect(orderWorkspaceUrl(42, 51, 'https://evil.example/path')).toBe('/manager/orders/kanban?orderId=42&proposalId=51');
    expect(() => readCatalogDecisionContext('?orderId=42')).toThrow('корректный заказ');
    expect(() => readCatalogDecisionContext('?orderId=4.2&proposalId=51')).toThrow();
  });

  it('keeps general and different proposal baskets separate, then adds to the exact target', async () => {
    const key = catalogDecisionSelectionStorageKey(identity);
    saveCatalogDecisionSelection([{ id: 90, title: 'Общая корзина' }], key);
    saveCatalogDecisionSelection([{ id: 91, title: 'Другой вариант' }], `${key}:order-42:proposal-50`);
    const attach = vi.spyOn(ManagerCatalogDecisionService, 'attachManagerCatalogDecisionToOrder').mockResolvedValue(targetOrder);
    const wrapper = await startWorkspace('?orderId=42&proposalId=51');
    const tray = wrapper.findComponent(CatalogDecisionSelectionTray);
    expect(tray.props('items')).toEqual([]);
    expect(wrapper.text()).toContain('Для кабинета');
    wrapper.findComponent(CatalogDecisionTable).vm.$emit('toggle', selectedModel);
    await flushPromises();
    expect(loadCatalogDecisionSelection(`${key}:order-42:proposal-51`)).toEqual([{ id: 11, title: 'Console 12' }]);
    tray.vm.$emit('attach-target');
    await flushPromises();
    expect(attach).toHaveBeenCalledWith(42, { product_ids: [11], mode: 'append_to_proposal', proposal_id: 51 });
    expect(location.pathname + location.search).toBe('/manager/orders/kanban?orderId=42&proposalId=51');
    expect(loadCatalogDecisionSelection(`${key}:order-42:proposal-51`)).toEqual([]);
    expect(loadCatalogDecisionSelection(key)).toEqual([{ id: 90, title: 'Общая корзина' }]);
    expect(loadCatalogDecisionSelection(`${key}:order-42:proposal-50`)).toEqual([{ id: 91, title: 'Другой вариант' }]);
  });

  it('retains selection and target when attaching fails', async () => {
    vi.spyOn(ManagerCatalogDecisionService, 'attachManagerCatalogDecisionToOrder').mockRejectedValue(new Error('temporary failure'));
    const wrapper = await startWorkspace('?orderId=42&proposalId=51');
    wrapper.findComponent(CatalogDecisionTable).vm.$emit('toggle', selectedModel);
    await flushPromises();
    wrapper.findComponent(CatalogDecisionSelectionTray).vm.$emit('attach-target');
    await flushPromises();
    expect(location.pathname).toBe('/manager/catalog-decision');
    expect(wrapper.findComponent(CatalogDecisionSelectionTray).props('items')).toHaveLength(1);
    expect(wrapper.find('[role="alert"]').exists()).toBe(true);
  });

  it('blocks a missing target instead of silently using the general order dialog', async () => {
    const attach = vi.spyOn(ManagerCatalogDecisionService, 'attachManagerCatalogDecisionToOrder');
    const wrapper = await startWorkspace('?orderId=42&proposalId=99');
    expect(wrapper.text()).toContain('Вариант предложения больше недоступен');
    const tray = wrapper.findComponent(CatalogDecisionSelectionTray);
    expect(tray.props('targeted')).toBe(true);
    expect(tray.props('canAttach')).toBe(false);
    tray.vm.$emit('attach-target');
    await flushPromises();
    expect(attach).not.toHaveBeenCalled();
  });

  it('does not let an old search response overwrite the new frost results', async () => {
    const wrapper = await startWorkspace();
    let finishOld!: (value: any) => void;
    const list = vi.mocked(catalogDecisionApi.list);
    list.mockImplementationOnce(() => new Promise(resolve => { finishOld = resolve; }));
    wrapper.findComponent(CatalogDecisionFilters).vm.$emit('update:modelValue', { heatingMin: -20 });
    await flushPromises();
    list.mockResolvedValueOnce({ items: [{ ...selectedModel, id: 30 }], meta: { page: 1, pages: 1, total: 1, limit: 40 } });
    wrapper.findComponent(CatalogDecisionFilters).vm.$emit('update:modelValue', { heatingMin: -30 });
    await flushPromises();
    finishOld({ items: [{ ...selectedModel, id: 20 }], meta: { page: 1, pages: 1, total: 1, limit: 40 } });
    await flushPromises();
    expect(wrapper.findComponent(CatalogDecisionTable).props('items').map((item: any) => item.id)).toEqual([30]);
  });
});


describe('catalog workspace usability', () => {
  it('starts with wall-first ordering and restores it explicitly after title sorting or a full reset', async () => {
    const wrapper = await startWorkspace('?orderId=42&proposalId=51');
    const table = wrapper.findComponent(CatalogDecisionTable);
    expect(catalogDecisionApi.list).toHaveBeenCalledWith(1, 40, { isPublished: true }, 'recommended', 'asc');
    table.vm.$emit('sort', 'title');
    await flushPromises();
    expect(new URLSearchParams(location.search).get('sort')).toBe('title');
    table.vm.$emit('sort', 'title');
    await flushPromises();
    expect(new URLSearchParams(location.search).get('direction')).toBe('desc');
    table.vm.$emit('sort', 'recommended');
    await flushPromises();
    expect(table.props('sort')).toBe('recommended');
    expect(table.props('direction')).toBe('asc');
    expect(new URLSearchParams(location.search).has('sort')).toBe(false);
    expect(new URLSearchParams(location.search).has('direction')).toBe(false);
    table.vm.$emit('sort', 'cooling_power');
    wrapper.findComponent(CatalogDecisionFilters).vm.$emit('update:modelValue', { isPublished: true, heatingMin: -25, indoorFormFactor: 'cassette' });
    await flushPromises();
    await wrapper.findAll('button').find(button => button.text() === 'Сбросить всё')!.trigger('click');
    await flushPromises();
    expect(catalogDecisionApi.list).toHaveBeenLastCalledWith(1, 40, { isPublished: true }, 'recommended', 'asc');
    expect(new URLSearchParams(location.search).get('proposalId')).toBe('51');
    expect(new URLSearchParams(location.search).has('form')).toBe(false);
  });

  it('explains empty results and changes stock or search only after the explicit action, preserving technical criteria', async () => {
    const wrapper = await startWorkspace('?form=cassette&heating=-25&coolingMinKw=7&wifi=builtin&q=Gree', { empty: true, renderTable: true });
    expect(wrapper.text()).toContain('только подтверждённые комплекты');
    expect(wrapper.text()).toContain('Технические фильтры не ослабляются автоматически');
    expect(wrapper.get('[aria-label="Выбранные фильтры"]').text()).toContain('Кассетный');
    expect(catalogDecisionApi.list).toHaveBeenCalledTimes(1);
    const technicalCriteria = { isPublished: true, indoorFormFactor: 'cassette', heatingMin: -25, coolingMinKw: 7, wifi: 'builtin' };
    await wrapper.findAll('button').find(button => button.text() === 'Показать также заказные')!.trigger('click');
    await flushPromises();
    expect(catalogDecisionApi.list).toHaveBeenLastCalledWith(1, 40, { ...technicalCriteria, search: 'Gree', includeOrderable: true }, 'recommended', 'asc');
    await wrapper.findAll('button').find(button => button.text() === 'Убрать поисковый запрос')!.trigger('click');
    await new Promise(resolve => setTimeout(resolve, 250));
    await flushPromises();
    expect(catalogDecisionApi.list).toHaveBeenLastCalledWith(1, 40, { ...technicalCriteria, search: undefined, includeOrderable: true }, 'recommended', 'asc');
    await wrapper.get('button[aria-label="Снять фильтр: Wi-Fi: встроенный"]').trigger('click');
    await flushPromises();
    expect(catalogDecisionApi.list).toHaveBeenLastCalledWith(1, 40, { ...technicalCriteria, search: undefined, wifi: undefined, includeOrderable: true }, 'recommended', 'asc');
    expect(new URLSearchParams(location.search).get('heating')).toBe('-25');
    expect(new URLSearchParams(location.search).get('form')).toBe('cassette');
    const resultsControls = wrapper.get('[aria-label="Управление результатами подбора"]');
    expect(resultsControls.find('[aria-label="Сортировка каталога"]').exists()).toBe(true);
    expect(resultsControls.find('[aria-label="Выбранные фильтры"]').exists()).toBe(true);
    await resultsControls.findAll('button').find(button => button.text() === 'Сбросить всё')!.trigger('click');
    await flushPromises();
    expect(catalogDecisionApi.list).toHaveBeenLastCalledWith(1, 40, { isPublished: true }, 'recommended', 'asc');
  });

  it.each([
    { capabilities: ['crm.manage'], visible: false },
    { capabilities: ['crm.manage', 'catalog.master.read'], visible: false },
    { capabilities: ['crm.manage', 'catalog.master.edit'], visible: false },
    { capabilities: ['crm.manage', 'catalog.master.read', 'catalog.master.edit'], visible: true },
  ])('shows catalog data guidance only with catalog management access: $visible', async ({ capabilities, visible }) => {
    const wrapper = await startWorkspace('', { capabilities, empty: true });
    expect(wrapper.find('a[href="/manager/products"]').exists()).toBe(visible);
    if (visible) {
      expect(wrapper.text()).toContain('Неполные или неподтверждённые данные');
      expect(wrapper.text()).not.toMatch(/Проблем[ыа]:?\s*\d/);
    }
  });

  it('blocks transfer and comparison while a restored item is outside the split scope', () => {
    const tray = mount(CatalogDecisionSelectionTray, { props: {
      items: [{ id: 11, title: 'Complete split' }, { id: 22, title: 'Indoor component' }],
      invalidIds: [22], validating: false, validationError: '',
    } });
    expect(tray.text()).toContain('Уберите отмеченные позиции');
    expect(tray.findAll('button').filter(button => button.text().includes('Сравнить') || button.text().includes('Новый заказ') || button.text().includes('Создать подборку')).every(button => button.attributes('disabled') !== undefined)).toBe(true);
    tray.unmount();
  });

  it('marks a restored component as unavailable without deleting its saved selection', async () => {
    const key = catalogDecisionSelectionStorageKey(identity);
    saveCatalogDecisionSelection([{ id: 11, title: 'Complete split' }, { id: 22, title: 'Indoor component' }], key);
    const wrapper = await startWorkspace();
    const tray = wrapper.findComponent(CatalogDecisionSelectionTray);
    expect(catalogDecisionApi.list).toHaveBeenCalledWith(
      1, 24, { isPublished: true, includeOrderable: true, productIds: [11, 22] }, 'title', 'asc',
    );
    expect(tray.props('invalidIds')).toEqual([22]);
    expect(tray.props('items')).toHaveLength(2);
    expect(loadCatalogDecisionSelection(key)).toHaveLength(2);
  });

  it('restores bookmarked criteria and retains exact target context on changes', async () => {
    const wrapper = await startWorkspace('?orderId=42&proposalId=51&coolingBtuClasses=30&retailMaxByn=4000&page=2&sort=retail_price');
    expect(catalogDecisionApi.list).toHaveBeenCalledWith(2, 40, expect.objectContaining({ coolingBtuClasses: [30], retailMaxByn: 4000 }), 'retail_price', 'asc');
    wrapper.findComponent(CatalogDecisionFilters).vm.$emit('update:modelValue', { isPublished: true, wifi: 'ready' });
    await flushPromises();
    expect(new URLSearchParams(location.search).get('wifi')).toBe('ready');
    expect(new URLSearchParams(location.search).get('proposalId')).toBe('51');
    expect(new URLSearchParams(location.search).has('coolingBtuClasses')).toBe(false);
  });

  it('retains table rows while loading but blocks selection of stale results', async () => {
    const wrapper = await startWorkspace();
    let finish!: (value: any) => void;
    vi.mocked(catalogDecisionApi.list).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    wrapper.findComponent(CatalogDecisionFilters).vm.$emit('update:modelValue', { heatingMin: -30 });
    await flushPromises();
    const table = wrapper.findComponent(CatalogDecisionTable);
    expect(table.props('items')).toEqual([selectedModel]);
    expect(table.props('busy')).toBe(true);
    table.vm.$emit('toggle', selectedModel);
    await flushPromises();
    expect(wrapper.findComponent(CatalogDecisionSelectionTray).props('items')).toEqual([]);
    finish({ items: [], meta: { page: 1, pages: 0, total: 0, limit: 40 } });
    await flushPromises();
    expect(wrapper.text()).toContain('Страница 1 из 1');
    expect(wrapper.text()).toContain('Показать также заказные');
  });

  it('hydrates restored cross-page selections with fresh server values for comparison', async () => {
    saveCatalogDecisionSelection([{ id: 11, title: 'Old title' }, { id: 22, title: 'Other page' }], catalogDecisionSelectionStorageKey(identity));
    const wrapper = await startWorkspace();
    vi.mocked(catalogDecisionApi.list).mockResolvedValueOnce({ items: [{ ...selectedModel, retail_price_byn: 2200 }, { id: 22, title: 'Other model', retail_price_byn: 3300 } as any], meta: { page: 1, pages: 1, total: 2, limit: 24 } });
    wrapper.findComponent(CatalogDecisionSelectionTray).vm.$emit('compare');
    await flushPromises();
    expect(catalogDecisionApi.list).toHaveBeenLastCalledWith(1, 24, { isPublished: true, includeOrderable: true, productIds: [11, 22] }, 'title', 'asc');
    const dialog = wrapper.findComponent(CatalogDecisionCompareDialog);
    expect(dialog.props('open')).toBe(true);
    expect(dialog.props('items').map((item: any) => item.retail_price_byn)).toEqual([2200, 3300]);
    expect(loadCatalogDecisionSelection(catalogDecisionSelectionStorageKey(identity))).toEqual([{ id: 11, title: 'Old title' }, { id: 22, title: 'Other page' }]);
  });
});


describe('catalog request cancellation', () => {
  it('aborts the superseded request immediately, before search debounce expires', async () => {
    vi.useFakeTimers();
    const wrapper = await startWorkspace('', { renderFilters: true });
    const cancelled = vi.fn();
    const pending = new CancelablePromise<any>((_resolve, _reject, onCancel) => onCancel(cancelled));
    const list = vi.mocked(catalogDecisionApi.list);
    list.mockReturnValueOnce(pending);
    await wrapper.findComponent(CatalogDecisionFilters).findAll('button').find(button => button.text() === '24')!.trigger('click');
    await flushPromises();
    const search = wrapper.get<HTMLInputElement>('input[aria-label^="Поиск модели"]');
    await search.setValue('Gree');
    expect(search.element.value).toBe('Gree');
    await flushPromises();
    expect(cancelled).toHaveBeenCalledTimes(1);
    expect(list).toHaveBeenCalledTimes(2);
    expect(wrapper.find('[role="alert"]').exists()).toBe(false);
    list.mockResolvedValueOnce({ items: [{ ...selectedModel, id: 24 }], meta: { page: 1, pages: 1, total: 1, limit: 40 } });
    await vi.advanceTimersByTimeAsync(220);
    await flushPromises();
    expect(wrapper.findComponent(CatalogDecisionTable).props('items').map((item: any) => item.id)).toEqual([24]);
    expect(wrapper.find('[role="alert"]').exists()).toBe(false);
  });

  it('aborts the active list request when leaving the workspace', async () => {
    const wrapper = await startWorkspace();
    const cancelled = vi.fn();
    vi.mocked(catalogDecisionApi.list).mockReturnValueOnce(
      new CancelablePromise<any>((_resolve, _reject, onCancel) => onCancel(cancelled)),
    );
    wrapper.findComponent(CatalogDecisionFilters).vm.$emit('update:modelValue', { coolingBtuClasses: [24] });
    await flushPromises();
    wrapper.unmount(); workspace = undefined;
    await flushPromises();
    expect(cancelled).toHaveBeenCalledTimes(1);
  });
});
