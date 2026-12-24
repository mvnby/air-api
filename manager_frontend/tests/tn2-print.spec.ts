import { flushPromises, mount } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import type { ManagedDocumentItem } from '../src/client';
import Tn2Print from '../src/features/documents/components/Tn2Print.vue';
import { openTn2Print } from '../src/features/documents/integrations/native-document-preview';

vi.mock('../src/features/documents/integrations/native-document-preview', () => ({ openTn2Print: vi.fn() }));

it('remembers each printer separately and never persists test mode', async () => {
  const document = { status: 'issued', id: 2 } as ManagedDocumentItem;
  const render = () => mount(Tn2Print, { props: { document, disabled: false } });
  let wrapper = render();
  const x = () => wrapper.findAll<HTMLInputElement>('input[type=number]')[0]!;
  const y = () => wrapper.findAll<HTMLInputElement>('input[type=number]')[1]!;
  const button = (text: string) => wrapper.findAll('button').find(b => b.text().includes(text))!;
  expect(wrapper.text()).toContain('А4, фактический размер (100%), без подгонки под область печати');
  expect(x().element.value).toBe('0');
  await x().setValue('6');
  expect(button('Открыть').attributes('disabled')).toBeDefined();
  await x().setValue('1.5');
  await y().setValue('-0.3');
  await button('Проба').trigger('click'); await flushPromises();
  expect(openTn2Print).toHaveBeenLastCalledWith(document, { x: 1.5, y: -0.3 }, true);
  await wrapper.get('input[maxlength="64"]').setValue('Склад');
  await button('Добавить').trigger('click');
  expect(x().element.value).toBe('0');
  await y().setValue('2');
  wrapper.unmount();
  wrapper = render();
  expect(y().element.value).toBe('2');
  await wrapper.get('select').setValue('0');
  expect(x().element.value).toBe('1.5');
  await button('Открыть').trigger('click');
  expect(openTn2Print).toHaveBeenLastCalledWith(document, { x: 1.5, y: -0.3 }, false);
  wrapper.unmount();
});
