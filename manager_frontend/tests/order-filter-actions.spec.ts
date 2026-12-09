import { mount } from '@vue/test-utils';
import { defineComponent, h, nextTick, ref } from 'vue';
import { describe, expect, it, vi } from 'vitest';
import OrdersToolbar from '../src/components/orders/OrdersToolbar.vue';
import KitlaneActionButton from '../src/components/ui/KitlaneActionButton.vue';

describe('Kitlane action button', () => {
  it('renders a native, focusable action without submitting a parent form by default', async () => {
    const click = vi.fn();
    const w = mount(KitlaneActionButton, {
      attachTo: document.body,
      props: { density: 'compact', variant: 'danger' },
      attrs: { 'aria-label': 'Удалить позицию', onClick: click },
    });
    try {
      expect(w.element).toBeInstanceOf(HTMLButtonElement);
      expect(w.attributes('type')).toBe('button');
      expect(w.attributes('aria-label')).toBe('Удалить позицию');
      expect(w.classes()).toEqual(expect.arrayContaining(['kitlane-button--compact', 'kitlane-button--danger']));
      (w.element as HTMLButtonElement).focus({ preventScroll: true });
      expect(document.activeElement).toBe(w.element);
      await w.trigger('click');
      expect(click).toHaveBeenCalledOnce();
      await w.setProps({ type: 'submit' });
      expect(w.attributes('type')).toBe('submit');
    } finally { w.unmount(); }
  });
});

describe('order toolbar local actions', () => {
  it('opens, clears, resets and closes with native focus and unchanged events', async () => {
    const reset = vi.fn(), submit = vi.fn();
    const host = defineComponent({
      setup() {
        const filtersOpen = ref(false), search = ref('Тест');
        return () => h(OrdersToolbar, {
          filtersOpen: filtersOpen.value, 'onUpdate:filtersOpen': (open) => { filtersOpen.value = open; },
          search: search.value, 'onUpdate:search': (s) => { search.value = s; },
          segment: 'all', view: 'list', statusFilter: '', workFilter: 'all', groupByCustomer: false,
          counts: { all: 0, followup: 0, unpaid: 0, planning: 0 },
          hiddenOnHoldCount: 0, visibleCount: 0, selectedCount: 0, hasActiveFilters: true,
          loading: false, loadFailed: false, transferLoading: false, onReset: reset, onSearchNow: submit,
        });
      },
    });
    const w = mount(host, { attachTo: document.body });
    try {
      const toggle = w.get<HTMLButtonElement>('[aria-label="Поиск и фильтры"]');
      const search = w.get<HTMLInputElement>('[aria-label="Поиск заказов"]');
      expect(toggle.attributes('aria-controls')).toBe('orders-options');
      await toggle.trigger('click');
      await nextTick();
      expect(toggle.attributes('aria-expanded')).toBe('true');
      expect(document.activeElement).toBe(search.element);

      const clear = w.get<HTMLButtonElement>('[aria-label="Очистить поиск заказов"]');
      expect(clear.attributes('type')).toBe('button');
      await clear.trigger('click');
      expect(search.element.value).toBe('');
      expect(submit).not.toHaveBeenCalled();
      await w.findAll('button').find(button => button.text() === 'Сбросить фильтры')!.trigger('click');
      expect(reset).toHaveBeenCalledOnce();

      await search.trigger('keydown', { key: 'Escape' });
      await nextTick();
      expect(toggle.attributes('aria-expanded')).toBe('false');
      expect(document.activeElement).toBe(toggle.element);

      await toggle.trigger('click');
      await w.get('button[aria-label="Закрыть фильтры"]').trigger('click');
      await nextTick();
      expect(document.activeElement).toBe(toggle.element);
    } finally { w.unmount(); }
  });
});
