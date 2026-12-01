import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../src/api';
import OnlinerImportModal from '../src/components/OnlinerImportModal.vue';

let wrapper: VueWrapper | undefined;
afterEach(() => {
  wrapper?.unmount();
  wrapper = undefined;
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

it.each(['button', 'Escape'])('closes the import dialog with %s and restores focus', async method => {
  vi.spyOn(api, 'getCurrentImportProductsJobStatus').mockRejectedValue(new Error('No current job'));
  const opener = document.body.appendChild(document.createElement('button'));
  opener.focus();
  wrapper = mount(OnlinerImportModal, { attachTo: document.body, global: { stubs: { teleport: true } } });
  await flushPromises();

  const dialog = wrapper.get('[role="dialog"]');
  expect(document.activeElement).toBe(dialog.element);
  const close = wrapper.get('button[aria-label="Закрыть импорт"]');
  if (method === 'button') await close.trigger('click');
  else await dialog.trigger('keydown', { key: 'Escape' });
  expect(wrapper.emitted('close')).toHaveLength(1);
  wrapper.unmount();
  wrapper = undefined;
  expect(document.activeElement).toBe(opener);
});
