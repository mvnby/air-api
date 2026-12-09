import { mount } from '@vue/test-utils';
import { describe, expect, it } from 'vitest';
import OrderLineEditorActions from '../src/components/orders/OrderLineEditorActions.vue';
import KitlaneActionButton from '../src/components/ui/KitlaneActionButton.vue';

describe('OrderLineEditorActions Kitlane buttons', () => {
  it.each(['товар', 'услугу'])('adds %s without offering removal', async (kind) => {
    const wrapper = mount(OrderLineEditorActions, { props: { add: true, commitLabel: `Добавить ${kind}` } });
    const buttons = wrapper.findAll('button');
    expect(wrapper.findAllComponents(KitlaneActionButton)).toHaveLength(2);
    expect(buttons.map((button) => button.text())).toEqual(['Отмена', `Добавить ${kind}`]);
    expect(buttons.every((button) => button.attributes('type') === 'button')).toBe(true);
    expect(wrapper.get('.kitlane-button--primary svg').attributes('aria-hidden')).toBe('true');
    await wrapper.get('.kitlane-button--primary').trigger('click');
    expect(wrapper.emitted('commit')).toEqual([[]]);
    expect(wrapper.emitted('remove')).toBeUndefined();
  });

  it.each([
    ['товар', 'order_product_remove'],
    ['услугу', 'order_service_remove'],
  ])('edits %s and preserves native order, labels, telemetry and events', async (kind, usage) => {
    const removeLabel = `Удалить ${kind} #1`;
    const wrapper = mount(OrderLineEditorActions, {
      props: { commitLabel: 'Применить', commitAriaLabel: 'Сохранить строку', cancelAriaLabel: 'Отменить правки', removeLabel, removeUsage: usage },
    });
    const buttons = wrapper.findAll('button');
    expect(wrapper.findAllComponents(KitlaneActionButton)).toHaveLength(3);
    expect(buttons.map((button) => button.attributes('aria-label'))).toEqual([removeLabel, 'Отменить правки', 'Сохранить строку']);
    expect(buttons.every((button) => button.attributes('type') === 'button')).toBe(true);
    const remove = wrapper.get('button.kitlane-button--danger');
    expect(remove.attributes('title')).toBe(removeLabel);
    expect(remove.attributes('data-order-usage')).toBe(usage);
    expect(remove.get('svg').attributes('aria-hidden')).toBe('true');
    for (const button of buttons) await button.trigger('click');
    for (const event of ['remove', 'cancel', 'commit']) expect(wrapper.emitted(event)).toEqual([[]]);
  });
});
