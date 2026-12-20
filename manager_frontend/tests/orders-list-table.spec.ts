import { flushPromises, mount } from '@vue/test-utils';
import { afterEach, describe, expect, it } from 'vitest';
import type { ManagerOrderListItemResponse } from '../src/client';
import type { OrderRenderItem } from '../src/components/orders/order-utils';
import OrderCardB2B from '../src/components/orders/OrderCardB2B.vue';
import OrderCardB2C from '../src/components/orders/OrderCardB2C.vue';
import OrderCustomerGroupCard from '../src/components/orders/OrderCustomerGroupCard.vue';
import OrderMoney from '../src/components/orders/OrderMoney.vue';
import { formatMoney, type CustomerOrderGroup } from '../src/components/orders/order-utils';
import OrderListRow from '../src/components/orders/OrderListRow.vue';
import OrdersListTable from '../src/components/orders/OrdersListTable.vue';
import OrdersViewToggle from '../src/components/orders/OrdersViewToggle.vue';
import { managerSession } from '../src/services/manager-session';

const order = (overrides: Partial<ManagerOrderListItemResponse> = {}): ManagerOrderListItemResponse => ({
  id: 501,
  status: 'negotiation',
  title: 'Проект кондиционирования офиса',
  created_at: '2026-09-10T10:00:00+03:00',
  next_followup_date: '2026-09-16',
  installation_date: '2026-09-22',
  total_amount: 12500,
  total_cost: 9000,
  margin: 3500,
  is_paid: false,
  balance_due: 7000,
  negotiation_status: 'awaiting_signature',
  needs_attention: false,
  awaiting_measurement: false,
  client_thinking: false,
  ready_for_execution: false,
  customer: {
    id: 10,
    type: 'company',
    name: 'ООО Северный ветер',
    phone: '+375291112233',
    inn: '123456789',
  },
  ...overrides,
});

describe('orders list table', () => {
  afterEach(() => { managerSession.auth.value = null; });
  it('keeps the order ID, one client line, and the exact negotiation substatus visible', () => {
    const wrapper = mount(OrderListRow, { props: { order: order(), segment: 'b2b', selectable: true } });

    expect(wrapper.text()).toContain('#501');
    expect(wrapper.text()).toContain('Переговоры');
    expect(wrapper.text()).toContain('Ожидаем договор');
    expect(wrapper.text()).toContain('Касание: 16.09.2026');
    expect(wrapper.text()).toContain('Работы: 22.09.2026');
    expect(wrapper.text().match(/ООО Северный ветер/g)).toHaveLength(1);
    expect(wrapper.text()).toContain('7 000 BYN');
  });

  it('uses the customer as the primary title once when an order has no title', () => {
    const wrapper = mount(OrderListRow, { props: { order: order({ title: null }), segment: 'b2b' } });

    expect(wrapper.text().match(/ООО Северный ветер/g)).toHaveLength(1);
    expect(wrapper.findAll('a.line-clamp-2')).toHaveLength(1);
    expect(wrapper.get('a.line-clamp-2').attributes('title')).toContain('ООО Северный ветер');
  });

  it('expands a customer group, selects all its orders, and forwards row actions', async () => {
    const first = order();
    const second = order({ id: 502, status: 'execution', execution_status: 'scheduled', balance_due: 0 });
    const items: OrderRenderItem[] = [{
      type: 'group',
      group: {
        id: 'customer-10-501-502',
        customerId: 10,
        customerName: 'ООО Северный ветер',
        originalCustomerName: 'ООО Северный ветер',
        orders: [first, second],
        totalAmount: 12500,
        margin: 3500,
        balanceDue: 7000,
        statusCounts: [{ status: 'negotiation', count: 1 }, { status: 'execution', count: 1 }],
        addresses: [],
        hiddenAddressCount: 0,
        hasOverdue: false,
        needsAttention: false,
      },
    }];
    const wrapper = mount(OrdersListTable, { props: { items, segment: 'b2b' } });

    expect(wrapper.text()).toContain('Сводка по клиенту');
    expect(wrapper.text()).not.toContain('#501');
    await wrapper.find('tbody tr button').trigger('click');
    expect(wrapper.text()).toContain('#501');
    expect(wrapper.text()).toContain('Работы назначены');

    await wrapper.find('input[aria-label="Выбрать группу ООО Северный ветер"]').setValue(true);
    expect(wrapper.emitted('toggleSelectMany')).toEqual([[{ orderIds: [501, 502], selected: true }]]);

    const firstOpen = wrapper.findAll('a').find((link) => link.text() === 'Открыть');
    await firstOpen!.trigger('click');
    expect(wrapper.emitted('open')).toEqual([[501]]);
  });

  it('keeps one pressed view, stable native buttons and both existing model values', async () => {
    const wrapper = mount(OrdersViewToggle, { props: { modelValue: 'kanban' }, attachTo: document.body });
    try {
      const group = wrapper.get('[role="group"][aria-label="Вид заказов"]');
      const buttons = group.findAll<HTMLButtonElement>('button');
      expect(buttons.map(button => button.text())).toEqual(['Канбан', 'Таблица']);
      for (const button of buttons) {
        expect(button.attributes('type')).toBe('button');
        expect(button.classes()).toContain('kitlane-button--compact');
        expect(button.get('svg').attributes('aria-hidden')).toBe('true');
      }
      const activeView = () => group.findAll('button[aria-pressed="true"]').map(button => button.text());
      expect(activeView()).toEqual(['Канбан']);
      const table = group.get<HTMLButtonElement>('button[aria-label="Таблица"]');
      expect(table.attributes('aria-pressed')).toBe('false');
      table.element.focus();
      await table.trigger('click');
      await wrapper.setProps({ modelValue: 'list' });
      expect(activeView()).toEqual(['Таблица']);
      expect(document.activeElement).toBe(table.element);
      await group.get('button[aria-label="Канбан"]').trigger('click');
      expect(wrapper.emitted('update:modelValue')).toEqual([['list'], ['kanban']]);
    } finally { wrapper.unmount(); }
  });

  it('sorts contact and margin explicitly while keeping amount non-sortable', async () => {
    const wrapper = mount(OrdersListTable, { props: { items: [{ type: 'order', order: order() }], segment: 'b2b' } });

    expect(wrapper.text()).toContain('Контакт');
    expect(wrapper.text()).toContain('Маржа ↕');
    await wrapper.get('th:nth-child(4) button').trigger('click');
    await wrapper.get('th:nth-child(5) button').trigger('click');

    expect(wrapper.emitted('update:sort')).toEqual([['followup_asc'], ['margin_desc']]);
  });

  it('does not render or sort margin in the read-only demo', () => {
    managerSession.auth.value = { demo_read_only: true } as any;
    const wrapper = mount(OrdersListTable, { props: { items: [{ type: 'order', order: order() }], segment: 'b2b' } });

    expect(wrapper.text()).not.toContain('Маржа');
    expect(wrapper.text()).toContain('12 500 BYN');
  });
});


describe('order list money presentation', () => {
  afterEach(() => { managerSession.auth.value = null; });
  const group = (value: number): CustomerOrderGroup => ({
    id: 'money-group', customerId: 10, customerName: 'Клиент', originalCustomerName: 'Клиент',
    orders: [order()], totalAmount: value, margin: value, balanceDue: value,
    statusCounts: [], addresses: [], hiddenAddressCount: 0, hasOverdue: false, needsAttention: false,
  });
  const callers = (value: number | null) => [
    mount(OrderCardB2B, { props: { order: order({ total_amount: value as number, margin: value, balance_due: 0 }), expanded: true } }),
    mount(OrderCardB2C, { props: { order: order({ total_amount: value as number, margin: value, balance_due: 0 }), expanded: true } }),
    mount(OrderListRow, { props: { order: order({ total_amount: value as number, margin: value, balance_due: 0 }), segment: 'b2b' } }),
  ];
  const allCallers = (value: number) => [...callers(value),
    mount(OrderCustomerGroupCard, { props: { group: group(value), segment: 'b2b', expanded: false, movingOrderIds: [], expandedOrderId: null } }),
    mount(OrdersListTable, { props: { items: [{ type: 'group', group: group(value) }], segment: 'b2b' } }),
  ];
  it.each([0, -12.34, 0.01, 10.001, 123456789.12])('preserves raw amount %s, precision and selectable BYN across all five callers', value => {
    for (const wrapper of allCallers(value)) {
      const money = wrapper.findAllComponents(OrderMoney);
      expect(money.length).toBeGreaterThanOrEqual(2);
      expect(money[0]!.text()).toBe(formatMoney(value));
      expect(money[1]!.text()).toBe(formatMoney(value));
      for (const field of money) {
        expect(field.get('.sr-only').text()).toBe('BYN');
        expect(field.get('svg').attributes('aria-hidden')).toBe('true');
      }
      wrapper.unmount();
    }
  });
  it('shows unknown source total and margin as missing while retaining a computed zero balance', () => {
    for (const wrapper of callers(null)) {
      const money = wrapper.findAllComponents(OrderMoney);
      expect(money[0]!.text()).toBe('—');
      expect(money[1]!.text()).toBe('—');
      expect(money[0]!.attributes('aria-label')).toBe('Нет данных');
      if (money.length === 3) expect(money[2]!.text()).toBe('0 BYN');
      wrapper.unmount();
    }
  });
  for (const [name, component] of [['B2B', OrderCardB2B], ['B2C', OrderCardB2C]] as const) {
    it(`retains payment branches and expansion interactions for ${name}`, async () => {
      const wrapper = mount(component, { props: { order: order({ balance_due: 0.01 }), expanded: false } });
      expect(wrapper.findAllComponents(OrderMoney)).toHaveLength(1);
      expect(wrapper.text()).toContain('Остаток: 0,01 BYN');
      await wrapper.get('article').trigger('click');
      expect(wrapper.emitted('toggleExpanded')).toEqual([[501]]);
      await wrapper.setProps({ expanded: true });
      expect(wrapper.findAllComponents(OrderMoney)).toHaveLength(3);
      await wrapper.setProps({ order: order({ balance_due: -1 }) });
      expect(wrapper.text()).toContain('Оплачено');
      await wrapper.setProps({ order: order({ total_amount: 0, balance_due: 0 }) });
      expect(wrapper.text()).toContain('Без суммы');
      wrapper.unmount();
    });
  }
  it('keeps demo margins hidden in all five callers', () => {
    managerSession.auth.value = { demo_read_only: true } as any;
    for (const wrapper of allCallers(10)) {
      expect(wrapper.text()).not.toContain('Маржа:');
      wrapper.unmount();
    }
  });
});


describe('native order opening links', () => {
  afterEach(() => { window.history.replaceState({}, '', '/manager/orders'); });
  for (const [name, component, extra] of [
    ['list', OrderListRow, { segment: 'b2b' }],
    ['B2B board', OrderCardB2B, { expanded: true }],
    ['B2C board', OrderCardB2C, { expanded: true }],
  ] as const) {
    it(`keeps a native URL and intercepts only an ordinary click in ${name}`, async () => {
      window.history.replaceState({}, '', '/manager/orders/kanban?company=42&site=minsk&search=office&groupBy=customer');
      const wrapper = mount(component as any, { props: { order: order(), ...extra } });
      const links = wrapper.findAll('a[href^="/manager/orders/501"]');
      expect(links.length).toBeGreaterThanOrEqual(2);
      for (const link of links) {
        const url = new URL(link.attributes('href')!, window.location.origin);
        expect(url.searchParams.get('returnTo')).toBe('/manager/orders/kanban?company=42&site=minsk&search=office&groupBy=customer');
        expect(url.searchParams.get('company')).toBe('42');
        expect(url.searchParams.get('site')).toBe('minsk');
      }
      const link = links.find(anchor => anchor.text() === order().title)!;
      expect(link).toBeDefined();
      const ordinary = new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 });
      link.element.dispatchEvent(ordinary);
      expect(ordinary.defaultPrevented).toBe(true);
      expect(wrapper.emitted('open')).toEqual([[501]]);
      expect(wrapper.emitted('toggleExpanded')).toBeUndefined();
      const events = [
        new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true }),
        new MouseEvent('click', { bubbles: true, cancelable: true, metaKey: true }),
        new MouseEvent('click', { bubbles: true, cancelable: true, shiftKey: true }),
        new MouseEvent('auxclick', { bubbles: true, cancelable: true, button: 1 }),
        new MouseEvent('contextmenu', { bubbles: true, cancelable: true, button: 2 }),
      ];
      for (const event of events) {
        let intercepted: boolean | undefined;
        const record = () => { intercepted = event.defaultPrevented; event.preventDefault(); };
        link.element.addEventListener(event.type, record, { once: true });
        link.element.dispatchEvent(event);
        expect(intercepted).toBe(false);
      }
      expect(wrapper.emitted('open')).toEqual([[501]]);
      expect(wrapper.emitted('toggleExpanded')).toBeUndefined();
      wrapper.unmount();
    });
  }
});

describe('order card controls', () => {
  for (const [name, component] of [['B2B', OrderCardB2B], ['B2C', OrderCardB2C]] as const) {
    it(`separates rename, expand, drag and navigation for ${name}`, async () => {
      const wrapper = mount(component, { attachTo: document.body, props: { order: order(), expanded: false } });
      const edit = () => wrapper.get('button[aria-label="Переименовать заказ №501"]');
      const expand = wrapper.get('button[aria-label="Раскрыть заказ"]');
      expect(expand.attributes('aria-expanded')).toBe('false');
      await expand.trigger('click');
      expect(wrapper.emitted('toggleExpanded')).toEqual([[501]]);
      await wrapper.setProps({ expanded: true });
      expect(expand.attributes('aria-expanded')).toBe('true');
      await edit().trigger('pointerdown');
      await wrapper.get('article').trigger('dragstart');
      expect(wrapper.emitted('dragStart')).toBeUndefined();
      await edit().trigger('click');
      expect(wrapper.get('input').element).toBe(document.activeElement);
      await wrapper.get('input').setValue('Черновик');
      await wrapper.get('input').trigger('keydown.esc');
      expect(wrapper.emitted('renameOrder')).toBeUndefined();
      expect(edit().element).toBe(document.activeElement);
      await edit().trigger('click');
      await wrapper.get('input').setValue('  Объект Б  ');
      await wrapper.get('form').trigger('submit');
      expect(wrapper.emitted('renameOrder')).toEqual([[{ orderId: 501, title: 'Объект Б' }]]);
      expect(wrapper.emitted('open')).toBeUndefined();
      expect(wrapper.emitted('toggleExpanded')).toHaveLength(1);
      await wrapper.setProps({ draggableDisabled: true });
      expect(wrapper.find('[aria-label="Переименовать заказ №501"]').exists()).toBe(false);
      expect(wrapper.findAll('a').some(link => link.text() === order().title)).toBe(true);
      wrapper.unmount();
    });
  }

  it('saves once when focus leaves the editor and keeps focus on its destination', async () => {
    const wrapper = mount(OrderCardB2B, { attachTo: document.body, props: { order: order(), expanded: false } });
    const edit = () => wrapper.get('button[aria-label="Переименовать заказ №501"]');
    const save = () => wrapper.get<HTMLButtonElement>('[aria-label="Сохранить название"]');
    const cancel = () => wrapper.get<HTMLButtonElement>('[aria-label="Отменить переименование"]');
    const destination = wrapper.get<HTMLButtonElement>('button[aria-label="Раскрыть заказ"]');
    await edit().trigger('click');
    await wrapper.get('input').setValue('Отменённое название');
    save().element.focus();
    cancel().element.focus();
    await flushPromises();
    expect(wrapper.find('form').exists()).toBe(true);
    await cancel().trigger('click');
    expect(wrapper.emitted('renameOrder')).toBeUndefined();
    await edit().trigger('click');
    await wrapper.get('input').setValue('Сохранённое название');
    save().element.focus();
    destination.element.focus();
    await flushPromises();
    expect(wrapper.find('form').exists()).toBe(false);
    expect(document.activeElement).toBe(destination.element);
    expect(wrapper.emitted('renameOrder')).toEqual([[{ orderId: 501, title: 'Сохранённое название' }]]);
    wrapper.unmount();
  });

  it('resolves a missing focus destination before saving an edited title', async () => {
    const wrapper = mount(OrderCardB2C, { attachTo: document.body, props: { order: order(), expanded: false } });
    await wrapper.get('[aria-label="Переименовать заказ №501"]').trigger('click');
    const input = wrapper.get('input');
    await input.setValue('Другое название');
    await input.trigger('focusout', { relatedTarget: null });
    expect(wrapper.find('form').exists()).toBe(true);
    expect(wrapper.emitted('renameOrder')).toBeUndefined();
    input.element.blur();
    await flushPromises();
    expect(wrapper.find('form').exists()).toBe(false);
    expect(document.activeElement).toBe(document.body);
    expect(wrapper.emitted('renameOrder')).toEqual([[{ orderId: 501, title: 'Другое название' }]]);
    wrapper.unmount();
  });

  it.each([
    { status: 'negotiation', negotiation_status: undefined, label: 'Ждет предложение', command: 'awaiting_offer' },
    { status: 'execution', execution_status: 'retired_stage', label: 'Назначить работы', command: 'execution:needs_schedule' },
  ])('matches the $status badge while allowing a legacy stage to be corrected', async ({ label, command, ...fields }) => {
    const wrapper = mount(OrderCardB2B, { props: { order: order(fields), expanded: false } });
    expect(wrapper.get('header').text()).toContain(label);
    await wrapper.get('[aria-label="Действия с заказом"]').trigger('click');
    const current = wrapper.get('button[aria-current="step"]');
    expect(current.text()).toBe(label);
    expect(current.attributes('disabled')).toBeUndefined();
    await current.trigger('click');
    expect(wrapper.emitted('quickStatus')).toEqual([[{ orderId: 501, status: command }]]);
    wrapper.unmount();
  });

  it('exposes the current stage, restores focus on Escape and dismisses on outside controls', async () => {
    const wrapper = mount(OrderCardB2B, { attachTo: document.body, props: { order: order(), expanded: false } });
    const trigger = wrapper.get('[aria-label="Действия с заказом"]');
    expect(trigger.attributes('aria-expanded')).toBe('false');
    await trigger.trigger('click');
    expect(trigger.attributes('aria-expanded')).toBe('true');
    const active = wrapper.get('button[aria-current="step"]');
    expect(active.text()).toBe('Ожидаем договор');
    expect(active.attributes('disabled')).toBeDefined();
    const move = wrapper.get('[role="group"] button');
    (move.element as HTMLButtonElement).focus();
    await move.trigger('keydown.esc');
    expect(trigger.attributes('aria-expanded')).toBe('false');
    expect(document.activeElement).toBe(trigger.element);
    await trigger.trigger('click');
    await wrapper.get('button[aria-label="Раскрыть заказ"]').trigger('click');
    await flushPromises();
    expect(trigger.attributes('aria-expanded')).toBe('false');
    expect(wrapper.emitted('quickStatus')).toBeUndefined();
    expect(wrapper.emitted('open')).toBeUndefined();
    wrapper.unmount();
  });
});
