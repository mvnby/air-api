import { mount } from '@vue/test-utils';
import { describe, expect, it } from 'vitest';
import OrdersBatchActions from '../src/components/orders/OrdersBatchActions.vue';

const props = {
  listMode: true, visibleCount: 3, selectedCount: 2,
  loading: false, loadFailed: false, transferLoading: false,
};

describe('OrdersBatchActions', () => {
  it.each([{ visibleCount: 0 }, { loading: true }, { loadFailed: true }])(
    'blocks selecting unavailable rows but preserves an existing selection with %o', async state => {
      const group = mount(OrdersBatchActions, { props: { ...props, ...state } });
      const buttons = group.findAll<HTMLButtonElement>('button');
      expect(buttons.map(b => b.text())).toEqual(['Выбрать показанные', 'Снять выбор', 'Экспорт 2', 'Импорт заказов']);
      expect(buttons.map(b => b.element.disabled)).toEqual([true, false, false, false]);
      for (const button of buttons) button.element.click();
      expect(group.emitted('selectAll')).toBeUndefined();
      for (const event of ['clearSelection', 'export', 'import']) expect(group.emitted(event)).toEqual([[]]);
    },
  );

  it('locks only file actions while a transfer runs, including in board mode', async () => {
    const group = mount(OrdersBatchActions, { props: { ...props, transferLoading: true } });
    const buttons = group.findAll<HTMLButtonElement>('button');
    expect(buttons.map(b => b.element.disabled)).toEqual([false, false, true, true]);
    for (const button of buttons) button.element.click();
    expect(group.emitted('selectAll')).toEqual([[]]);
    expect(group.emitted('clearSelection')).toEqual([[]]);
    expect(group.emitted('export')).toBeUndefined();
    expect(group.emitted('import')).toBeUndefined();
    await group.setProps({ listMode: false });
    expect(group.findAll('button').map(b => b.text())).toEqual(['Экспорт 2', 'Импорт заказов']);
    await group.setProps({ selectedCount: 0, transferLoading: false });
    expect(group.findAll('button').map(b => b.text())).toEqual(['Импорт заказов']);
    expect(group.get<HTMLButtonElement>('button').element.disabled).toBe(false);
  });
});
