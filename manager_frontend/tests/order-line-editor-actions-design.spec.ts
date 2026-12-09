import { mount } from '@vue/test-utils';
import { describe, expect, it } from 'vitest';
import OrderLineEditorActions from '../src/components/orders/OrderLineEditorActions.vue';

describe('proposal line editor common actions', () => {
  it('distinguishes add, apply and delete while preserving button actions', async () => {
    const wrapper = mount(OrderLineEditorActions, {
      props: { inFlow: true, add: true, commitLabel: 'Добавить товар' },
    });
    const commit = wrapper.get('.kitlane-button--primary');
    expect(commit.text()).toBe('Добавить товар');
    expect(commit.get('svg').classes()).toContain('lucide-plus');
    expect(wrapper.find('.kitlane-button--danger').exists()).toBe(false);
    await commit.trigger('click');
    await wrapper.setProps({ add: false, commitLabel: 'Применить', removeLabel: 'Удалить товар' });
    expect(commit.get('svg').classes()).toContain('lucide-check');
    const remove = wrapper.get('button[aria-label="Удалить товар"]');
    expect(remove.classes()).toContain('kitlane-button--danger');
    await remove.trigger('click');
    const cancel = wrapper.get('button:not(.kitlane-button--primary):not(.kitlane-button--danger)');
    expect(cancel.text()).toBe('Отмена');
    await cancel.trigger('click');
    expect(wrapper.emitted('commit')).toEqual([[]]);
    expect(wrapper.emitted('remove')).toEqual([[]]);
    expect(wrapper.emitted('cancel')).toEqual([[]]);
  });
});
