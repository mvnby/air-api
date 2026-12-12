import { mount } from '@vue/test-utils';
import { describe, expect, it, vi } from 'vitest';
import DateTimeField from '../src/components/ui/DateTimeField.vue';

describe('DateTimeField', () => {
  it('keeps the existing local time picker and emits the full date and time by default', async () => {
    const field = mount(DateTimeField, { props: { label: 'Визит' } });
    const input = field.get('input[type="datetime-local"]');
    const picker = vi.fn();
    Object.defineProperty(input.element, 'showPicker', { value: picker });
    await field.get('button[aria-label="Выбрать Визит"]').trigger('click');
    expect(picker).toHaveBeenCalledOnce();
    await input.setValue('2026-03-23T12:15');
    expect(field.emitted('update:modelValue')).toEqual([['2026-03-23T12:15']]);
    field.unmount();
  });

  it('uses the native date control, links a visible error and preserves the date without conversion', async () => {
    const field = mount(DateTimeField, { props: { id: 'to', type: 'date', label: 'По дату', error: 'Ошибка периода' } });
    const input = field.get('input[type="date"].kitlane-control');
    expect(field.find('button').exists()).toBe(false);
    expect(input.attributes('aria-invalid')).toBe('true');
    expect(field.get('#' + input.attributes('aria-describedby')).text()).toBe('Ошибка периода');
    await input.setValue('2026-05-01');
    expect(field.emitted('update:modelValue')).toEqual([['2026-05-01']]);
    await field.setProps({ error: '', disabled: true });
    expect(input.attributes('aria-invalid')).toBeUndefined();
    expect(input.attributes('disabled')).toBeDefined();
    field.unmount();
  });
});
