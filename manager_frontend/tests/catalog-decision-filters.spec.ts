import { defineComponent, h } from 'vue';
import { mount } from '@vue/test-utils';
import { describe, expect, it } from 'vitest';

import CatalogDecisionFilters from '../src/components/catalog-decision/CatalogDecisionFilters.vue';
import { defaultCatalogDecisionFilters } from '../src/services/catalog-decision-api';

const brands = [{ id: 1, title: 'MDV' }, { id: 2, title: 'Gree' }];
const series = [{ id: 10, title: 'MDSAG', brandId: 1 }, { id: 20, title: 'Pular', brandId: 2 }];
const buttonByText = (wrapper: ReturnType<typeof mount>, text: string) => wrapper.findAll('button').find(button => button.text() === text)!;

describe('CatalogDecisionFilters', () => {
  it('starts with every form available and distinguishes nominal kW search from BTU class buttons', () => {
    const wrapper = mount(CatalogDecisionFilters, { props: { modelValue: defaultCatalogDecisionFilters(), brands, series } });
    const search = wrapper.get('input[aria-label^="Поиск модели"]');
    expect(search.attributes('placeholder')).toContain('7 кВт');
    expect(wrapper.get(`[id="${search.attributes('aria-describedby')}"]`).text()).toContain('номинальная мощность охлаждения 7 кВт');
    expect(wrapper.text()).not.toMatch(/Бытовые|Полупром/);
    expect(buttonByText(wrapper, 'Настенный').attributes('aria-pressed')).toBe('false');
    expect(buttonByText(wrapper, 'Кассетный').attributes('aria-pressed')).toBe('false');
    expect(buttonByText(wrapper, '7').attributes('aria-pressed')).toBe('false');
    expect(wrapper.emitted('update:modelValue')).toBeUndefined();
  });
  it('keeps the result area compact while retaining active advanced criteria', async () => {
    const wrapper = mount(CatalogDecisionFilters, { props: { modelValue: { heatingMin: -25, brandIds: [1] }, brands, series }, attachTo: document.body });
    const toggle = wrapper.get('button[aria-controls="catalog-extra-filters"]');
    expect(toggle.attributes('aria-expanded')).toBe('false');
    expect(wrapper.get('#catalog-extra-filters').isVisible()).toBe(false);
    expect(wrapper.get('input[aria-label="Бюджет до, BYN"]').isVisible()).toBe(true);
    expect(toggle.text()).toContain('2');
    await toggle.trigger('click');
    expect(wrapper.get('#catalog-extra-filters').isVisible()).toBe(true);
    expect(buttonByText(wrapper, '-25 °C').attributes('aria-pressed')).toBe('true');
    await toggle.trigger('click');
    expect(wrapper.emitted('update:modelValue')).toBeUndefined();
    wrapper.unmount();
  });

  it('shows series only for selected brands and keeps brand selection multi-value', async () => {
    const wrapper = mount(CatalogDecisionFilters, { props: { modelValue: { isPublished: true }, brands, series } });

    expect(wrapper.text()).not.toContain('Серии выбранных брендов');
    await buttonByText(wrapper, 'MDV').trigger('click');
    expect(wrapper.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ brandIds: [1] });

    await wrapper.setProps({ modelValue: { isPublished: true, brandIds: [1] } });
    expect(wrapper.text()).toContain('MDSAG');
    expect(wrapper.text()).not.toContain('Pular');
  });

  it('keeps BTU selection multi-value across the two compact groups', async () => {
    const wrapper = mount(CatalogDecisionFilters, { props: { modelValue: { isPublished: true, coolingBtuClasses: [9] }, brands, series } });

    await buttonByText(wrapper, '30').trigger('click');
    expect(wrapper.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ coolingBtuClasses: [9, 30] });
    expect(buttonByText(wrapper, '7').attributes('aria-pressed')).toBe('false');
  });

  it('uses wifi state and direct stock selection without legacy hasWifi criteria', async () => {
    const wrapper = mount(CatalogDecisionFilters, { props: { modelValue: { isPublished: true, hasWifi: true }, brands, series } });

    await buttonByText(wrapper, 'Встроенный').trigger('click');
    expect(wrapper.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ wifi: 'builtin', hasWifi: undefined });
    await buttonByText(wrapper, 'Все').trigger('click');
    expect(wrapper.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ includeOrderable: true });
  });

  it('keeps invalid budget ranges local and emits criteria after the range is valid', async () => {
    const wrapper = mount(CatalogDecisionFilters, { props: { modelValue: { isPublished: true }, brands, series } });
    const budgetInputs = wrapper.findAll('input[aria-label^="Бюджет"]');

    await budgetInputs[0]!.setValue('1000');
    const emittedBeforeInvalidMaximum = wrapper.emitted('update:modelValue')?.length;
    await budgetInputs[1]!.setValue('500');
    expect(wrapper.text()).toContain('Минимум не может быть больше максимума.');
    expect(wrapper.emitted('update:modelValue')).toHaveLength(emittedBeforeInvalidMaximum ?? 0);
    expect(wrapper.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ retailMinByn: 1000 });

    await wrapper.setProps({ modelValue: { isPublished: true, retailMinByn: 1000, isInverter: true } });
    expect(wrapper.text()).toContain('Минимум не может быть больше максимума.');

    await budgetInputs[1]!.setValue('1500');
    expect(wrapper.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ retailMinByn: 1000, retailMaxByn: 1500 });
  });

  it('links the local range error to both budget controls without repeating IDs', async () => {
    const props = { modelValue: { isPublished: true }, brands, series };
    const host = mount(defineComponent({
      setup: () => () => h('div', [h(CatalogDecisionFilters, props), h(CatalogDecisionFilters, props)]),
    }));
    const [first, second] = host.findAllComponents(CatalogDecisionFilters) as [ReturnType<typeof mount>, ReturnType<typeof mount>];
    for (const wrapper of [first, second]) {
      const search = wrapper.get('input[aria-label^="Поиск модели"]');
      expect(search.classes()).toContain('kitlane-control');
      const [min, max] = wrapper.findAll<HTMLInputElement>('input[aria-label^="Бюджет"]');
      await min!.setValue('1000');
      await max!.setValue('0500');
      const alert = wrapper.get('[role="alert"]');
      expect([min, max].map(input => input!.attributes('aria-describedby'))).toEqual([alert.attributes('id'), alert.attributes('id')]);
      expect([min, max].map(input => input!.attributes('aria-invalid'))).toEqual(['true', 'true']);
      expect(min!.classes()).toContain('kitlane-control--compact');
      for (const input of [min!, max!]) {
        expect(input.element.type).toBe('number');
        expect(input.attributes('step')).toBe('1');
        expect(input.attributes('inputmode')).toBeUndefined();
      }
      expect(max!.element.value).toBe('0500');
    }
    expect(first.get('[role="alert"]').attributes('id')).not.toBe(second.get('[role="alert"]').attributes('id'));
    expect(first.get('input[aria-label^="Поиск модели"]').attributes('aria-describedby')).not.toBe(second.get('input[aria-label^="Поиск модели"]').attributes('aria-describedby'));
    const [min, max] = first.findAll<HTMLInputElement>('input[aria-label^="Бюджет"]');
    await min!.setValue('0');
    expect(first.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ retailMinByn: 0, retailMaxByn: 500 });
    expect(max!.attributes('aria-describedby')).toBeUndefined();
    expect(min!.attributes('aria-invalid')).toBe('false');
    await min!.setValue('');
    expect(first.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ retailMinByn: undefined, retailMaxByn: 500 });
    await max!.setValue('500.25');
    expect(max!.element.value).toBe('500.25');
    expect(first.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ retailMinByn: undefined, retailMaxByn: 500.25 });
    host.unmount();
  });

  it('selects a frost threshold and an equipment silhouette by direct click', async () => {
    const wrapper = mount(CatalogDecisionFilters, { props: { modelValue: defaultCatalogDecisionFilters(), brands, series } });

    await buttonByText(wrapper, '-25 °C').trigger('click');
    expect(wrapper.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ heatingMin: -25 });
    await buttonByText(wrapper, 'Консольный').trigger('click');
    expect(wrapper.emitted('update:modelValue')?.at(-1)?.[0]).toMatchObject({ indoorFormFactor: 'console' });
    expect(buttonByText(wrapper, 'Консольный').find('svg').exists()).toBe(true);
  });

  it('keeps the selected brands visible while collapsing a long brand list', async () => {
    const manyBrands = Array.from({ length: 10 }, (_, index) => ({ id: index + 1, title: `Бренд ${index + 1}` }));
    const wrapper = mount(CatalogDecisionFilters, { props: { modelValue: { isPublished: true, brandIds: [10] }, brands: manyBrands, series: [] } });

    expect(wrapper.text()).toContain('Бренд 10');
    await buttonByText(wrapper, 'Ещё 1').trigger('click');
    expect(wrapper.find('input[aria-label="Найти бренд"]').exists()).toBe(true);
  });

  it('clears an invalid local range when the parent increments resetKey', async () => {
    const wrapper = mount(CatalogDecisionFilters, { props: { modelValue: { isPublished: true }, brands, series, resetKey: 0 } });
    const budgetInputs = wrapper.findAll('input[aria-label^="Бюджет"]');

    await budgetInputs[0]!.setValue('1000');
    await budgetInputs[1]!.setValue('500');
    expect(wrapper.get('[role="alert"]').text()).toContain('Минимум не может быть больше максимума.');

    await wrapper.setProps({ resetKey: 1 });
    expect(wrapper.find('[role="alert"]').exists()).toBe(false);
    expect((budgetInputs[1]!.element as HTMLInputElement).value).toBe('');
  });
});
