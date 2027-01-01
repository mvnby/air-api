import { flushPromises, mount } from '@vue/test-utils';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import InstallationShowcasePanel from '../src/features/settings/InstallationShowcasePanel.vue';

const calls = vi.hoisted(() => ({ get: vi.fn(), check: vi.fn(), save: vi.fn() }));
vi.mock('../src/client', () => ({
  ManagerStorefrontSettingsService: {
    getManagerInstallationShowcase: calls.get, previewManagerInstallationAct: calls.check,
    updateManagerInstallationShowcase: calls.save,
  },
}));
const state = { today: '2027-01-31', version: 4, dates: [], busy: ['2027-02-02'], cases: [], hidden_examples: [], enabled: true };
const act = { order_id: 123, document_id: 98, completed_on: '2026-07-14', price_byn: 456.32 };
beforeEach(() => {
  vi.clearAllMocks();
  calls.get.mockResolvedValue(state);
  calls.check.mockResolvedValue(act);
  calls.save.mockImplementation(async payload => ({ ...state, ...payload, version: 5 }));
});

describe('publishing installation examples', () => {
  it('only publishes explicitly marked days and the approved preview', async () => {
    const page = mount(InstallationShowcasePanel);
    await flushPromises();
    const days = page.findAll('button[aria-pressed]');
    expect(days).toHaveLength(30);
    expect(days[1]!.attributes('disabled')).toBeDefined();
    await days[0]!.trigger('click');
    await page.get('input[type=number]').setValue('123');
    await page.get('form').trigger('submit');
    await flushPromises();
    expect(page.text()).toContain('456.32 BYN');
    expect(page.get('button.kitlane-button--primary:not([aria-pressed])').attributes('disabled')).toBeDefined();
    await page.get('input[type=checkbox]').setValue(true);
    await page.get('button.kitlane-button--primary:not([aria-pressed])').trigger('click');
    await flushPromises();
    expect(calls.save).toHaveBeenCalledWith({ version: 4, dates: ['2027-02-01'], cases: [{ ...act, confirmed: true, example: 'haier-indoor' }] });
    await page.get('.kitlane-button--danger').trigger('click');
    await page.get('button.kitlane-button--primary:not([aria-pressed])').trigger('click');
    expect(calls.save).toHaveBeenLastCalledWith({ version: 5, dates: ['2027-02-01'], cases: [] });
  });

  it('clears consent when the photo changes and exposes save conflicts', async () => {
    const page = mount(InstallationShowcasePanel);
    await flushPromises();
    await page.get('input[type=number]').setValue('123');
    await page.get('form').trigger('submit');
    await flushPromises();
    await page.get('input[type=checkbox]').setValue(true);
    await page.get('select').setValue('kinghome-outdoor');
    expect(page.find('input[type=checkbox]').exists()).toBe(false);
    calls.save.mockRejectedValueOnce({ status: 409, body: { detail: 'Обновите даты' } });
    await page.get('button[aria-pressed]').trigger('click');
    await page.get('button.kitlane-button--primary:not([aria-pressed])').trigger('click');
    await flushPromises();
    expect(page.get('[role=alert]').text()).toContain('Обновите даты');
  });
});
