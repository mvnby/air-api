import { flushPromises, mount, shallowMount, type VueWrapper } from '@vue/test-utils';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ManagerOrderDetailResponse } from '../src/client';
import OrderDocumentsWorkspace from '../src/components/orders/OrderDocumentsWorkspace.vue';
import OrderDocumentsPanel from '../src/components/orders/OrderDocumentsPanel.vue';

const documentStubs = {
  OrderAsyncPanel: false,
  OrderDrawerSection: {
    name: 'OrderDrawerSection',
    props: { summary: String, hasError: Boolean, flat: Boolean },
    template: '<section><slot /></section>',
  },
  OrderDocumentsPanel: {
    name: 'OrderDocumentsPanel',
    data: () => ({ draft: '' }),
    template: '<input data-testid="google-doc-draft" v-model="draft" />',
  },
};

const baseOrder = {
  id: 42,
  status: 'negotiation',
  created_at: '2026-07-31T10:00:00Z',
  total_amount: 3_200,
  total_cost: 2_000,
  margin: 1_200,
  is_paid: false,
  customer: {
    id: 11,
    type: 'individual',
    name: 'Анна',
    phone: '+375291112233',
  },
  documents: [],
  product_lines: [],
  service_lines: [],
  needs_attention: false,
  awaiting_measurement: false,
  client_thinking: false,
  ready_for_execution: false,
} as ManagerOrderDetailResponse;

const mountedWrappers: VueWrapper[] = [];

afterEach(() => {
  for (const wrapper of mountedWrappers.splice(0)) wrapper.unmount();
  vi.restoreAllMocks();
});

describe('OrderDocumentsWorkspace', () => {
  it('keeps customer messaging links next to the document workspace', () => {
    const wrapper = shallowMount(OrderDocumentsWorkspace, {
      props: {
        order: baseOrder,
        expanded: true,
        productLines: [],
        total: 3_200,
      },
      global: { components: { OrderDocumentsPanel }, stubs: documentStubs },
    });
    mountedWrappers.push(wrapper);

    const whatsapp = wrapper.get('a[href^="https://wa.me/"]');
    expect(whatsapp.attributes('href')).toContain('375291112233');
    expect(decodeURIComponent(whatsapp.attributes('href'))).toContain('3 200 BYN');
    expect(wrapper.get('a[href^="viber://"]').attributes('href')).toContain('375291112233');
  });

  it('offers document creation without requiring a contract first', () => {
    const wrapper = shallowMount(OrderDocumentsWorkspace, {
      props: {
        order: {
          ...baseOrder,
          customer: { id: 12, type: 'company', name: 'ООО Климат', inn: '123456789' },
        } as ManagerOrderDetailResponse,
        expanded: true,
        productLines: [],
        total: 0,
      },
      global: { components: { OrderDocumentsPanel }, stubs: documentStubs },
    });
    mountedWrappers.push(wrapper);

    const section = wrapper.getComponent({ name: 'OrderDrawerSection' });
    expect(section.props('summary')).toBe('Документов нет');
    expect(section.props('hasError')).toBe(false);
    expect(section.props('flat')).toBe(true);
  });

  it('mounts the Google editor only on first use and keeps it mounted when returning to CRM documents', async () => {
    const wrapper = shallowMount(OrderDocumentsWorkspace, {
      props: { order: baseOrder, expanded: true, productLines: [], total: 0 },
      global: { components: { OrderDocumentsPanel }, stubs: documentStubs },
    });
    mountedWrappers.push(wrapper);

    expect(wrapper.findComponent({ name: 'OrderDocumentsPanel' }).exists()).toBe(false);
    await wrapper.get('button:nth-of-type(2)').trigger('click');
    await flushPromises();
    expect(wrapper.findComponent({ name: 'OrderDocumentsPanel' }).exists()).toBe(true);
    await wrapper.get('[data-testid="google-doc-draft"]').setValue('Незаписанный черновик');
    (wrapper.vm as unknown as { openNative: () => void }).openNative();
    await wrapper.vm.$nextTick();
    expect(wrapper.findComponent({ name: 'OrderDocumentsPanel' }).exists()).toBe(true);
    expect((wrapper.get('[data-testid="google-doc-draft"]').element as HTMLInputElement).value).toBe('Незаписанный черновик');
    expect(wrapper.text()).toContain('DOCX · В CRM');
  });
});

it.each([['tn2', 'ТН-2'], ['ttn1', 'ТТН-1']])('sends %s print choices without editing commercial lines', async (type, label) => {
  const { ManagerContractsService, ManagerDocsService, ManagerDocumentSystemService, ManagerOrdersService, ManagerService } = await import('../src/client');
  vi.spyOn(ManagerDocsService, 'getManagerOrderDocuments').mockResolvedValue({
    items: [{ id: 7, order_id: 42, doc_type: 'contract', number: 'TEST-1' }],
  } as any);
  vi.spyOn(ManagerDocsService, 'getDocTemplates').mockResolvedValue({ items: [] } as any);
  vi.spyOn(ManagerContractsService, 'getManagerCustomerContracts').mockResolvedValue({ items: [] } as any);
  vi.spyOn(ManagerService, 'getManagerCustomerBranches').mockResolvedValue({ items: [] } as any);
  vi.spyOn(ManagerDocumentSystemService, 'getManagerWaybillComposition').mockResolvedValue({
    source_revision: 'a'.repeat(64),
    lines: [{ order_product_line_id: 10, product_id: 5, title: 'Комплект', country: '', quantity: 1, unit_price: '1803.00', components: null }],
  });
  const generate = vi.spyOn(ManagerOrdersService, 'generateManagerOrderDocument').mockResolvedValue({ edit_url: 'https://example.test/sheet' } as any);
  const patch = vi.spyOn(ManagerOrdersService, 'patchManagerOrder');
  vi.spyOn(window, 'open').mockReturnValue(null);
  const wrapper = mount(OrderDocumentsPanel, {
    props: { order: baseOrder, activeProposalId: 8 },
    global: { stubs: { OrderEmailHistory: true, DocumentSendModal: true, DocumentList: true } },
  });
  mountedWrappers.push(wrapper);
  await flushPromises();
  await wrapper.findAll('button').find(button => button.text() === 'Создать')!.trigger('click');
  await wrapper.vm.$nextTick();
  await wrapper.findAll('button').find(button => button.text() === label)!.trigger('click');
  await flushPromises();
  const editor = wrapper.get('[data-testid="native-waybill-composition"]');
  await editor.get('textarea').setValue('Название для отгрузки');
  await wrapper.get('[data-order-usage="document_create"]').trigger('click');
  await flushPromises();
  expect(generate).toHaveBeenCalledOnce();
  const args = generate.mock.calls[0]!;
  expect([args[0], args[1], args[5], args[6]]).toEqual([42, type, 8, 7]);
  expect(args.at(-1)).toMatchObject({ waybill_composition: {
    source_revision: 'a'.repeat(64), lines: [{ order_product_line_id: 10, components: [
      { title: 'Название для отгрузки', country: '', unit_price: '1803.00' },
    ] }],
  } });
  expect(patch).not.toHaveBeenCalled();
});
