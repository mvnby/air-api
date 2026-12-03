import { DOMWrapper, mount } from '@vue/test-utils';
import { nextTick } from 'vue';
import { describe, expect, it } from 'vitest';
import MeasurementUnitInput from '../src/components/ui/MeasurementUnitInput.vue';

function mountUnit(value = '', disabled = false) {
  const wrapper = mount(MeasurementUnitInput, {
    attachTo: document.body,
    props: { modelValue: value, disabled, 'onUpdate:modelValue': (text: string) => wrapper.setProps({ modelValue: text }) },
    attrs: { maxlength: 40, required: true },
  });
  const field = wrapper.get('input');
  const list = () => document.getElementById(field.attributes('aria-controls') ?? '');
  const options = () => Array.from(list()?.querySelectorAll<HTMLElement>('[role="option"]') ?? []);
  return { wrapper, field, list, options };
}

describe('measurement unit suggestions', () => {
  it('browses all choices on focus with a prefilled unit and saves only the selected short form', async () => {
    const { wrapper, field, options } = mountUnit('компл.');
    try {
      field.element.focus();
      await nextTick();
      expect(options().slice(0, 3).map(option => option.firstElementChild?.textContent)).toEqual(['Штука', 'Комплект', 'Услуга']);
      expect(wrapper.emitted('update:modelValue')).toBeUndefined();
      expect(field.element.required).toBe(true);
      expect(field.element.maxLength).toBe(40);
      await new DOMWrapper(options()[2]!).trigger('click');
      expect(field.element.value).toBe('усл.');
      expect(field.attributes('aria-expanded')).toBe('false');
    } finally { wrapper.unmount(); }
  });

  it.each([['ш', 'шт.'], ['У', 'усл.'], ['штуки', 'шт.'], ['м2', 'м²']])('finds %s and accepts the highlighted option with Enter', async (query, expected) => {
    const { wrapper, field, options } = mountUnit();
    try {
      await field.setValue(query);
      expect(options()[0]?.lastElementChild?.textContent).toBe(expected);
      expect(field.element.value).toBe(query);
      await field.trigger('keydown', { key: 'ArrowDown' });
      expect(field.attributes('aria-activedescendant')).toBe(options()[0]!.id);
      await field.trigger('keydown', { key: 'Enter' });
      expect(field.element.value).toBe(expected);
      expect(field.attributes('aria-expanded')).toBe('false');
    } finally { wrapper.unmount(); }
  });

  it('keeps literal text on escape, blur and reopening, including old and custom values', async () => {
    const { wrapper, field, list } = mountUnit('погонный метр трассы');
    try {
      await field.trigger('click');
      expect(list()).not.toBeNull();
      await field.setValue('ш');
      await field.trigger('keydown', { key: 'Escape' });
      expect(list()).toBeNull();
      expect(field.element.value).toBe('ш');
      await field.setValue('выезд бригады');
      await field.trigger('blur');
      await field.trigger('click');
      expect(list()).not.toBeNull();
      expect(field.element.value).toBe('выезд бригады');
    } finally { wrapper.unmount(); }
  });

  it('leaves locked estimate units disabled', async () => {
    const { wrapper, field, list } = mountUnit('м', true);
    try {
      expect(field.element.disabled).toBe(true);
      await field.trigger('click');
      expect(list()).toBeNull();
      expect(wrapper.emitted('update:modelValue')).toBeUndefined();
    } finally { wrapper.unmount(); }
  });
});
