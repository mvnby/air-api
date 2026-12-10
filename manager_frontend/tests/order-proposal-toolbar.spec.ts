import { mount, type VueWrapper } from '@vue/test-utils';
import { describe, expect, it } from 'vitest';
import type { OrderProposalResponse } from '../src/client';
import OrderProposalToolbar from '../src/components/orders/OrderProposalToolbar.vue';

const proposal = (status: OrderProposalResponse['status'], selected = true): OrderProposalResponse => ({
  id: 1,
  order_id: 590,
  name: 'Основной вариант',
  status,
  is_selected: selected,
  total_amount: 1200,
  product_lines: [{ id: 12, product_title: 'Тестовый товар', quantity: 1, price: 1200, is_installation_included: false, installation_price: 0, line_total: 1200 }],
});

const buttonByText = (toolbar: VueWrapper, text: string) => {
  const button = toolbar.findAll('button').find((candidate) => candidate.text() === text);
  if (!button) throw new Error('Missing button: ' + text);
  return button;
};

describe('OrderProposalToolbar', () => {
  it('uses the compact primary action and preserves select/finish semantics and loading guard', async () => {
    const toolbar = mount(OrderProposalToolbar, { props: { proposals: [proposal('draft', false)] } });
    const choose = buttonByText(toolbar, 'Сделать активным');
    expect(choose.classes()).toEqual(expect.arrayContaining(['kitlane-button--compact', 'kitlane-button--primary']));
    await choose.trigger('click');
    expect(toolbar.emitted('select')).toEqual([[proposal('draft', false)]]);

    await toolbar.setProps({ proposals: [proposal('draft')], loading: true });
    const finish = toolbar.get('button.kitlane-button--primary');
    expect(finish.attributes('disabled')).toBeDefined();
    await finish.trigger('click');
    expect(toolbar.emitted('change-status')).toBeUndefined();
    await toolbar.setProps({ loading: false });
    await finish.trigger('click');
    expect(toolbar.emitted('change-status')).toEqual([['ready_to_send']]);
  });

  it('keeps the more-actions toggle and Escape behavior', async () => {
    const toolbar = mount(OrderProposalToolbar, { props: { proposals: [proposal('draft')] } });
    const menu = toolbar.get('button[aria-label="Действия с предложением"]');
    expect(menu.classes()).toContain('kitlane-button--compact');
    expect(menu.classes()).not.toContain('kitlane-button--primary');
    await menu.trigger('click');
    expect(menu.attributes('aria-expanded')).toBe('true');
    expect(buttonByText(toolbar, 'Переименовать').exists()).toBe(true);
    await menu.trigger('keydown', { key: 'Escape' });
    expect(menu.attributes('aria-expanded')).toBe('false');
    expect(toolbar.text()).not.toContain('Переименовать');
  });

  it('records a negative response with a neutral action, then still supports creating from empty', async () => {
    const toolbar = mount(OrderProposalToolbar, { props: { proposals: [proposal('sent')] } });
    await toolbar.get('button.kitlane-button--primary').trigger('click');
    expect(buttonByText(toolbar, 'Принято').classes()).toContain('kitlane-button--primary');
    const reject = buttonByText(toolbar, 'Отклонено');
    expect(reject.classes()).toContain('kitlane-button--compact');
    expect(reject.classes()).not.toContain('kitlane-button--danger');
    await reject.trigger('click');
    expect(toolbar.emitted('change-status')).toEqual([['rejected']]);
    expect(toolbar.text()).not.toContain('Как ответил клиент?');

    await toolbar.setProps({ proposals: [] });
    const create = buttonByText(toolbar, 'Создать предложение');
    expect(create.classes()).toContain('kitlane-button--primary');
    expect(create.classes()).not.toContain('kitlane-button--compact');
    await create.trigger('click');
    expect(toolbar.emitted('create')).toEqual([[]]);
  });
});

describe('proposal action component wiring', () => {
  it('keeps menu events, conditional actions and decorative icons on native buttons', async () => {
    const first = proposal('ready_to_send');
    const second = { ...proposal('draft', false), id: 2 };
    const toolbar = mount(OrderProposalToolbar, { props: { proposals: [first, second], activeProposalId: 1 } });
    const toggle = toolbar.get('button[aria-label="Действия с предложением"]');
    for (const [label, event, payload] of [
      ['Переименовать', 'rename', []], ['Создать копию', 'duplicate', []],
      ['Альтернативный вариант', 'create', []], ['Отметить отправленным', 'change-status', ['sent']],
      ['Вернуть в черновик', 'change-status', ['draft']], ['Перенести в архив', 'archive', []],
    ] as const) {
      await toggle.trigger('click');
      const action = buttonByText(toolbar, label);
      expect(action.attributes('type')).toBe('button');
      expect(action.classes()).toContain('kitlane-button--plain');
      expect(action.get('svg').attributes()).toMatchObject({ 'aria-hidden': 'true', focusable: 'false' });
      await action.trigger('click');
      expect(toolbar.emitted(event)?.at(-1)).toEqual(payload);
      expect(toggle.attributes('aria-expanded')).toBe('false');
    }
    await toolbar.setProps({ proposals: [proposal('draft')] });
    await toggle.trigger('click');
    expect(toolbar.text()).not.toContain('Перенести в архив');
    expect(toolbar.text()).not.toContain('Отметить отправленным');
    expect(toolbar.text()).not.toContain('Вернуть в черновик');
  });
});
