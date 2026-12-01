import { flushPromises, mount } from '@vue/test-utils';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  listTenantCatalog: vi.fn(),
  searchMasterCatalog: vi.fn(),
}));

vi.mock('../src/client', () => ({
  OpenAPI: {},
  ManagerService: { smartSearchProducts: mocks.searchMasterCatalog },
  ManagerTenantCatalogService: {
    listManagerTenantCatalogProducts: mocks.listTenantCatalog,
  },
}));

import {
  MANAGER_CAPABILITY,
  isManagerPathAllowed,
} from '../src/manager-capabilities';
import { coreNavItems, navSections, workspaceNavigation, searchNavSections } from '../src/manager-navigation';
import TenantCatalogView from '../src/views/TenantCatalogView.vue';
import { sanitizeEquipmentComponentPayload } from '../src/components/equipment/equipment-component-permissions';
import { api } from '../src/api';
import { managerSession } from '../src/services/manager-session';

const tenantManagerAuth = {
  username: 'tenant-manager-test', staff_user_id: 7, tenant_id: 2,
  capabilities: [
    MANAGER_CAPABILITY.crmManage,
    MANAGER_CAPABILITY.catalogMasterRead,
    MANAGER_CAPABILITY.storefrontOffersRead,
    MANAGER_CAPABILITY.storefrontCollectionsManage,
  ],
};

const allowedCatalogProduct = {
  id: 1,
  title: 'Allowed Model',
  slug: 'allowed-model',
  brand_title: 'Safe Brand',
  series_title: 'Safe Series',
  main_image: null,
  product_kind: 'split',
  is_inverter: true,
  power_cooling: 2.5,
  offer_id: 10,
  offer_status: 'active',
  offer_is_published: true,
  effective_price: 1750,
  allowed: true,
};

describe('tenant manager capabilities', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.listTenantCatalog.mockResolvedValue({
      items: [
        allowedCatalogProduct,
        {
          id: 2,
          title: 'Blocked Model',
          slug: 'blocked-model',
          brand_title: null,
          series_title: null,
          main_image: null,
          product_kind: 'split',
          is_inverter: false,
          power_cooling: null,
          offer_id: null,
          offer_status: null,
          offer_is_published: null,
          effective_price: null,
          allowed: false,
        },
      ],
      meta: { page: 1, limit: 100, total: 2, pages: 1 },
    });
    managerSession.auth.value = tenantManagerAuth as any;
  });

  it('opens remuneration only with its separate financial read capability', () => {
    expect(isManagerPathAllowed({ capabilities: ['crm.manage'] }, '/manager/worker-pay')).toBe(false);
    expect(isManagerPathAllowed({ capabilities: ['worker.pay.read'] }, '/manager/worker-pay')).toBe(true);
    expect(isManagerPathAllowed({ capabilities: ['installer.works.read'] }, '/manager/my-pay')).toBe(true);
  });

  it('allows CRM, the read-only catalog and exact storefront collections', () => {
    for (const path of [
      '/manager',
      '/manager/leads',
      '/manager/orders/kanban',
      '/manager/catalog-decision',
      '/manager/personal-offers',
      '/manager/calendar',
      '/manager/tasks',
      '/manager/customers',
      '/manager/equipment',
      '/manager/mail',
      '/manager/mail/outbox',
      '/manager/products',
      '/manager/product-collections',
    ]) {
      expect(isManagerPathAllowed(tenantManagerAuth, path), path).toBe(true);
    }
    for (const path of [
      '/manager/products/1',
      '/manager/brands',
      '/manager/suppliers',
      '/manager/suppliers/prices',
      '/manager/supply',
      '/manager/media',
      '/manager/staff',
      '/manager/settings',
      '/manager/settings/calls',
      '/manager/calls',
    ]) {
      expect(isManagerPathAllowed(tenantManagerAuth, path), path).toBe(false);
    }

    const nav = workspaceNavigation(tenantManagerAuth);
    expect(nav.primary.map(item => item.label)).toEqual(['Входящие', 'Заказы', 'Подбор оборудования', 'Клиенты']);
    expect(nav.personal.map(item => item.label)).toEqual(['Поручения', 'Календарь']);
    const search = (term: string) => searchNavSections(nav.groups, term).flatMap(group => group.items.map(item => item.path));
    expect(search('контрагент')).toEqual(['/manager/customers']);
    expect(search('переговоры')).toEqual(['/manager/orders']);
    expect(search('КП')).toEqual(['/manager/personal-offers']);
    expect(search('тендер')).toEqual([]);
    expect(search('резервные')).toEqual([]);
    const installer = workspaceNavigation({ capabilities: [MANAGER_CAPABILITY.installerWorksRead] });
    expect(installer.primary.map(item => item.path)).toEqual(['/manager/my-work', '/manager/my-money', '/manager/my-pay']);
    expect(installer.groups.map(group => group.id)).toEqual(['daily']);
  });

  it('lets a partner owner configure only their document contour', () => {
    const partnerOwnerAuth = {
      capabilities: [
        ...tenantManagerAuth.capabilities,
        MANAGER_CAPABILITY.staffManage,
        MANAGER_CAPABILITY.analyticsManage,
        MANAGER_CAPABILITY.documentsManage,
        MANAGER_CAPABILITY.settingsManage,
        MANAGER_CAPABILITY.servicesManage,
      ],
    };

    expect(isManagerPathAllowed(partnerOwnerAuth, '/manager/settings/documents')).toBe(true);
    expect(isManagerPathAllowed(partnerOwnerAuth, '/manager/settings')).toBe(true);
    expect(isManagerPathAllowed(partnerOwnerAuth, '/manager/settings/calls')).toBe(false);
    expect(isManagerPathAllowed(partnerOwnerAuth, '/manager/calls')).toBe(false);
    expect(isManagerPathAllowed(partnerOwnerAuth, '/manager/settings/platform')).toBe(false);
    expect(isManagerPathAllowed(partnerOwnerAuth, '/manager/tariffs')).toBe(true);
    expect(isManagerPathAllowed(partnerOwnerAuth, '/manager/installation-rates')).toBe(true);
    expect(isManagerPathAllowed(partnerOwnerAuth, '/manager/service-estimates')).toBe(true);
    expect(isManagerPathAllowed(partnerOwnerAuth, '/manager/settings/backup')).toBe(false);
    expect(
      navSections.flatMap(section => section.items)
        .filter(item => !item.requiredCapability || partnerOwnerAuth.capabilities.includes(item.requiredCapability))
        .map(item => item.label),
    ).toContain('Документы CRM');
    expect(
      navSections.flatMap(section => section.items)
        .filter(item => !item.requiredCapability || partnerOwnerAuth.capabilities.includes(item.requiredCapability))
        .map(item => item.label),
    ).toContain('Настройки');
    expect(
      navSections.flatMap(section => section.items)
        .filter(item => !item.requiredCapability || partnerOwnerAuth.capabilities.includes(item.requiredCapability))
        .map(item => item.label),
    ).toEqual(expect.arrayContaining(['Тарифы смет', 'Расценки на монтаж', 'Сметы услуг']));
  });

  it('opens private calls only with the server pilot capability, outside the global menu', () => {
    const pilotAuth = { capabilities: [...tenantManagerAuth.capabilities, MANAGER_CAPABILITY.callRecordingsManage] };
    expect(isManagerPathAllowed(pilotAuth, '/manager/settings/calls')).toBe(true);
    expect(isManagerPathAllowed(pilotAuth, '/manager/calls')).toBe(true);
    expect([...coreNavItems, ...navSections.flatMap(section => section.items)].some(item => item.label === 'Записи звонков')).toBe(false);
  });

  it('renders the safe projection without edit, supplier or price controls', async () => {
    const wrapper = mount(TenantCatalogView);
    await flushPromises();

    expect(mocks.listTenantCatalog).toHaveBeenCalledWith(1, 100, undefined, undefined);
    expect(wrapper.text()).toContain('Allowed Model');
    expect(wrapper.text()).toContain('1 750 BYN');
    expect(wrapper.text()).toContain('Разрешён');
    expect(wrapper.text()).toContain('Не разрешён');
    expect(wrapper.text()).not.toContain('Себестоимость');
    expect(wrapper.text()).not.toContain('Поставщик');
    expect(wrapper.get('button[aria-label="Открыть карточку Allowed Model"]').text()).toBe('Allowed Model');
    expect(wrapper.findAll('button').some(button => /Редактировать|Удалить|Изменить цену/.test(button.text()))).toBe(false);
    wrapper.unmount();
    expect(wrapper.findAll('a')).toHaveLength(0);
  });

  it('paginates the full catalog and resets page for search and availability filters', async () => {
    mocks.listTenantCatalog
      .mockResolvedValueOnce({ items: [], meta: { page: 1, limit: 100, total: 1235, pages: 13 } })
      .mockResolvedValueOnce({ items: [], meta: { page: 2, limit: 100, total: 1235, pages: 13 } })
      .mockResolvedValueOnce({ items: [], meta: { page: 1, limit: 100, total: 14, pages: 1 } })
      .mockResolvedValueOnce({ items: [], meta: { page: 1, limit: 100, total: 7, pages: 1 } });
    const wrapper = mount(TenantCatalogView);
    await flushPromises();

    expect(wrapper.text()).toContain('Страница 1 из 13');
    const nextButton = wrapper.findAll('button').find(button => button.text() === 'Далее');
    expect(nextButton).toBeDefined();
    await nextButton!.trigger('click');
    await flushPromises();
    expect(mocks.listTenantCatalog).toHaveBeenLastCalledWith(2, 100, undefined, undefined);
    expect(wrapper.text()).toContain('Страница 2 из 13');

    await wrapper.get('input[aria-label="Поиск по каталогу"]').setValue('Daikin');
    await wrapper.get('form').trigger('submit');
    await flushPromises();
    expect(mocks.listTenantCatalog).toHaveBeenLastCalledWith(1, 100, 'Daikin', undefined);
    expect(wrapper.text()).toContain('Страница 1 из 1');

    await wrapper.get('select[aria-label="Фильтр доступности"]').setValue('allowed');
    await flushPromises();
    expect(mocks.listTenantCatalog).toHaveBeenLastCalledWith(1, 100, 'Daikin', true);
    wrapper.unmount();
  });

  it('removes supplier fields from tenant equipment component commands', () => {
    const payload = {
      title: 'Indoor unit',
      supplier_id: null,
      supplier_invoice_number: 'INV-1',
      supplier_invoice_date: '2026-08-19T00:00:00',
    };
    expect(sanitizeEquipmentComponentPayload(payload, false)).toEqual({
      title: 'Indoor unit',
    });
    expect(sanitizeEquipmentComponentPayload(payload, true)).toEqual(payload);
  });

  it('uses master-catalog search for compatibility editing without CRM permission', async () => {
    managerSession.auth.value = { ...tenantManagerAuth, capabilities: [MANAGER_CAPABILITY.catalogMasterRead, MANAGER_CAPABILITY.catalogMasterEdit] } as any;
    mocks.searchMasterCatalog.mockResolvedValue({ items: [{ id: 2, title: 'Master model' }] });
    const products = await api.smartSearchProducts('Master', 20);
    expect(mocks.listTenantCatalog).not.toHaveBeenCalled();
    expect(mocks.searchMasterCatalog).toHaveBeenCalledWith('Master', 20, undefined, undefined, undefined, undefined, undefined, undefined, undefined, undefined);
    expect(products).toEqual([{ id: 2, title: 'Master model' }]);
  });

  it('uses only allowed tenant catalog products in the CRM product picker', async () => {
    mocks.listTenantCatalog.mockResolvedValueOnce({
      items: [allowedCatalogProduct],
      meta: { page: 1, limit: 20, total: 1, pages: 1 },
    });
    const products = await api.smartSearchProducts('Allowed', 20);

    expect(mocks.listTenantCatalog).toHaveBeenLastCalledWith(1, 20, 'Allowed', true);
    expect(products).toEqual([
      expect.objectContaining({
        id: 1,
        title: 'Allowed Model',
        price: 1750,
      }),
    ]);
    expect(products[0]).not.toHaveProperty('cost');
    expect(products[0]).not.toHaveProperty('supplier_id');
    expect(products[0]).not.toHaveProperty('source_url');
  });
});
