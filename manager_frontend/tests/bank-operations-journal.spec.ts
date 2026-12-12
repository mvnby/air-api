import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { BankOperationListResponse, BankOperationResponse } from '../src/client';
import { cancelActiveDialog, resetUiFeedbackForTests, submitActiveDialog, uiDialogState, uiNotifications } from '../src/services/ui-feedback';
import BankReceiptsView from '../src/views/BankReceiptsView.vue';
import BankOperationsJournal from '../src/components/payments/BankOperationsJournal.vue';

const mail = vi.hoisted(() => ({
  listManagerBankReceipts: vi.fn(),
  importManagerBankReceipts: vi.fn(),
  listManagerBankOperations: vi.fn(),
  setManagerBankExpenseCategory: vi.fn(),
  exportManagerBankOperations: vi.fn(),
  importManagerBankArchive: vi.fn(),
}));
const downloadCsv = vi.hoisted(() => vi.fn());
vi.mock('../src/client', () => ({ ManagerMailService: mail }));
vi.mock('../src/services/download-csv', () => ({ downloadCsv }));

const income: BankOperationResponse = {
  key: 'credit-1', direction: 'income', expense_category: null, amount: '24.01', currency: 'BYN', account: 'OUR-BYN',
  occurred_at: '2026-04-30T21:15:00Z', status: 'posted', document_number: '428',
  counterparty: 'Заказчик', counterparty_unp: '123456789', counterparty_account: 'PARTNER-BYN',
  purpose: 'Оплата по договору', receipt_id: 15, matched_order_id: 77, balance_after: '124.99', parse_error: null,
};
const expense: BankOperationResponse = {
  ...income, key: 'mail:2', direction: 'expense', counterparty: 'Арендодатель', currency: 'USD',
  occurred_at: '2026-05-01T22:30:00', purpose: 'Аренда офиса', account: 'OUR-USD', amount: '50.99',
  receipt_id: null, matched_order_id: null, balance_after: null,
};
const report: BankOperationListResponse = {
  items: [income, expense], total: 76, page: 1, limit: 50, excluded_count: 2,
  totals: [
    { account: 'OUR-BYN', currency: 'BYN', income: '9007199254740993.05', expense: '0.00', net: '9007199254740993.05', count: 40 },
    { account: 'OUR-USD', currency: 'USD', income: '0.00', expense: '981.15', net: '-981.15', count: 34 },
  ],
  top_recipients: [{ counterparty: 'Крупный получатель', counterparty_unp: '321123321', amount: '750.01', currency: 'USD', count: 15 }],
  expense_categories: [{ code: 'taxes', label: 'Налоги' }, { code: 'rent', label: 'Аренда' }],
  category_totals: [{ category: null, currency: 'USD', amount: '981.15', count: 34 }],
};
const archive = { processed: 15, created: 4, duplicates: 11, failed: 1, dry_run: true };
const list = mail.listManagerBankOperations;
const saveCategory = mail.setManagerBankExpenseCategory;
const archiveCall = mail.importManagerBankArchive;
let wrapper: VueWrapper;

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

function button(name: string) {
  return wrapper.findAll('button').find(node => node.text().includes(name))!;
}

async function startView() {
  wrapper = mount(BankReceiptsView, { attachTo: document.body });
  await flushPromises();
}

async function startJournal() {
  wrapper = mount(BankOperationsJournal, { props: { active: true, revision: 0 } });
  await flushPromises();
}

beforeEach(() => {
  list.mockResolvedValue(report);
  mail.listManagerBankReceipts.mockResolvedValue({ items: [], page: 1, limit: 50, total: 0 });
  mail.importManagerBankReceipts.mockResolvedValue({ processed: 4, created: 1, journal_created: 3, expenses: 2, duplicates: 1, failed: 0 });
  archiveCall.mockImplementation(async dryRun => ({ ...archive, dry_run: dryRun }));
});

afterEach(() => {
  wrapper?.unmount();
  vi.useRealTimers();
  vi.resetAllMocks();
  resetUiFeedbackForTests();
});

describe('Bank payments tabs and imports', () => {
  it('starts on receipts, lazily loads the accessible journal and keeps the receipt form', async () => {
    await startView();
    expect(wrapper.get('h1').text()).toBe('Банковские операции');
    expect(wrapper.text()).toContain('уведомления банка по почте');
    expect(mail.listManagerBankReceipts).toHaveBeenCalledTimes(1);
    expect(list).not.toHaveBeenCalled();
    const [receipts, journal] = wrapper.findAll('[role="tab"]');
    expect(receipts!.attributes('aria-selected')).toBe('true');
    const order = wrapper.get('input[placeholder="ID заказа"]');
    await order.setValue('77');
    await receipts!.trigger('keydown', { key: 'ArrowRight' });
    await flushPromises();
    expect(document.activeElement).toBe(journal!.element);
    expect(journal!.attributes('aria-selected')).toBe('true');
    expect(wrapper.get('#' + journal!.attributes('aria-controls')).isVisible()).toBe(true);
    expect(wrapper.get('input[type="file"]').isVisible()).toBe(false);
    expect(list).toHaveBeenCalledWith(1, 50, undefined, undefined, undefined, undefined, undefined, undefined);
    expect(archiveCall).not.toHaveBeenCalled();
    await journal!.trigger('keydown', { key: 'Home' });
    expect(order.element).toHaveProperty('value', '77');
    expect(document.activeElement).toBe(receipts!.element);
    expect(mail.listManagerBankReceipts).toHaveBeenCalledTimes(1);
  });

  it('refreshes the visible tab after checking mail and refreshes the other tab only on opening', async () => {
    await startView();
    await button('Журнал операций').trigger('click');
    await button('Проверить почту').trigger('click');
    await flushPromises();
    expect(mail.importManagerBankReceipts).toHaveBeenCalledWith(50);
    expect(wrapper.text()).toContain('расходов — 2');
    expect(wrapper.text()).toContain('поступлений — 1');
    expect(list).toHaveBeenCalledTimes(2);
    expect(mail.listManagerBankReceipts).toHaveBeenCalledTimes(1);
    await button('Поступления').trigger('click');
    await flushPromises();
    expect(mail.listManagerBankReceipts).toHaveBeenCalledTimes(2);
    await button('Проверить почту').trigger('click');
    await flushPromises();
    expect(list).toHaveBeenCalledTimes(2);
    expect(mail.listManagerBankReceipts).toHaveBeenCalledTimes(3);
  });

  it('previews all saved mail, allows cancel and indexes only after explicit confirmation', async () => {
    await startView();
    await button('Журнал операций').trigger('click');
    await button('Проверить архив').trigger('click');
    await flushPromises();
    expect(archiveCall.mock.calls).toEqual([[true]]);
    expect(uiDialogState.description).toContain('операций — 4');
    expect(uiDialogState.description).toContain('ошибкой разбора — 1');
    expect(uiDialogState.description).toContain('за все даты');
    cancelActiveDialog();
    await flushPromises();
    expect(archiveCall.mock.calls).toEqual([[true]]);
    await button('Проверить архив').trigger('click');
    await flushPromises();
    await submitActiveDialog();
    await flushPromises();
    expect(archiveCall.mock.calls).toEqual([[true], [true], [false]]);
    expect(mail.importManagerBankReceipts).not.toHaveBeenCalled();
    expect(mail.listManagerBankReceipts).toHaveBeenCalledTimes(1);
    expect(list).toHaveBeenCalledTimes(2);
    expect(wrapper.text()).toContain('Из архива добавлено операций — 4');
  });

  it('does not request confirmation for an empty archive or for a preview from a closed tab', async () => {
    await startView();
    await button('Журнал операций').trigger('click');
    archiveCall.mockResolvedValueOnce({ ...archive, created: 0, failed: 0 });
    await button('Проверить архив').trigger('click');
    await flushPromises();
    expect(wrapper.text()).toContain('Новых операций нет');
    expect(uiDialogState.open).toBe(false);
    const pending = deferred<typeof archive>();
    archiveCall.mockReturnValueOnce(pending.promise);
    await button('Проверить архив').trigger('click');
    await button('Поступления').trigger('click');
    await button('Журнал операций').trigger('click');
    pending.resolve(archive);
    await flushPromises();
    expect(uiDialogState.open).toBe(false);
    expect(archiveCall.mock.calls).toEqual([[true], [true]]);
  });
});

describe('BankOperationsJournal', () => {
  it('displays whole-filter totals and recipients, exact amounts, local dates and excluded rows without order actions', async () => {
    list.mockResolvedValueOnce({ ...report, items: [
      income, { ...expense, matched_order_id: 45 },
      { ...expense, key: 'bad', amount: null, currency: null, status: 'parse_failed', parse_error: 'Сумма неизвестна' },
      { ...income, key: 'cancelled', status: 'void' },
    ] });
    await startJournal();
    expect(wrapper.text()).toContain('9 007 199 254 740 993,05 BYN');
    expect(wrapper.text()).toContain('-981,15 USD');
    expect(wrapper.text()).toContain('Крупный получатель');
    expect(wrapper.text()).toContain('750,01 USD');
    expect(wrapper.text()).toContain('Исключено из итогов — 2');
    const [credit, debit, invalid, cancelled] = wrapper.findAll('tbody tr.operation');
    expect(credit!.text()).toContain('01.05.2026');
    expect(credit!.text()).toContain('00:15');
    expect(credit!.text()).toContain('Заказ #77');
    expect(credit!.text()).toContain('УНП 123456789');
    expect(credit!.text()).toContain('PARTNER-BYN');
    expect(credit!.text()).toContain('Платёж № 428');
    expect(debit!.text()).toContain('22:30');
    expect(debit!.text()).toContain('Расход');
    expect(debit!.text()).toContain('Аренда офиса');
    expect(debit!.text()).not.toContain('Заказ');
    expect(debit!.find('a,button').exists()).toBe(false);
    expect(wrapper.findAll('[role="toolbar"]')).toHaveLength(1);
    expect(wrapper.get('[role="toolbar"]').attributes('aria-label')).toContain('Арендодатель');
    expect(invalid!.text()).toContain('Ошибка разбора · вне итогов');
    expect(invalid!.text()).toContain('Сумма неизвестна');
    expect(invalid!.get('[aria-label="Нет данных"]').text()).toBe('—');
    expect(cancelled!.text()).toContain('Аннулирована · вне итогов');
  });

  it('sends one set of inclusive filters for paging and the full Excel export, and resets to page one', async () => {
    vi.useFakeTimers();
    await startJournal();
    await wrapper.get('#bank-start').setValue('2026-05-01');
    await wrapper.get('#bank-end').setValue('2026-05-01');
    await wrapper.get('select').setValue('expense');
    await wrapper.get('input[list="bank-currencies"]').setValue('usd');
    await wrapper.get('input[type="search"]').setValue(' аренда ');
    await vi.advanceTimersByTimeAsync(300);
    const args = ['2026-05-01', '2026-05-01', 'expense', 'USD', 'аренда', undefined];
    expect(list).toHaveBeenCalledTimes(2);
    expect(list).toHaveBeenLastCalledWith(1, 50, ...args);
    await button('Вперёд').trigger('click');
    await flushPromises();
    expect(list).toHaveBeenLastCalledWith(2, 50, ...args);
    mail.exportManagerBankOperations.mockResolvedValueOnce('Документ;Сумма\r\n012;25,70');
    await button('CSV для Excel').trigger('click');
    await flushPromises();
    expect(mail.exportManagerBankOperations).toHaveBeenCalledWith(...args);
    expect(downloadCsv).toHaveBeenCalledWith('Документ;Сумма\r\n012;25,70', 'bank-operations.csv');
    await button('Сбросить фильтры').trigger('click');
    await vi.advanceTimersByTimeAsync(300);
    expect(list).toHaveBeenCalledTimes(4);
    expect(list).toHaveBeenLastCalledWith(1, 50, undefined, undefined, undefined, undefined, undefined, undefined);
  });

  it('sets, replaces and clears a category directly, updating the report without remounting the row', async () => {
    let category: BankOperationResponse['expense_category'] = null;
    saveCategory.mockImplementation(async (_key, body) => { category = body.category; });
    list.mockImplementation(async () => ({
      ...report, items: [{ ...expense, expense_category: category }],
      category_totals: [{ category, currency: 'USD', amount: '50.99', count: 1 }],
    }));
    await startJournal();
    const rent = button('Аренда');
    const taxes = button('Налоги');
    const summary = () => wrapper.get('[aria-labelledby="bank-category-totals"]').text();
    expect(summary()).toContain('Без категории');
    expect(rent.attributes('aria-pressed')).toBe('false');
    await rent.trigger('click');
    await flushPromises();
    expect(rent.element).toBe(button('Аренда').element);
    expect(rent.attributes('aria-pressed')).toBe('true');
    expect(summary()).toContain('Аренда');
    expect(summary()).toContain('50,99');
    await taxes.trigger('click');
    await flushPromises();
    expect(taxes.attributes('aria-pressed')).toBe('true');
    expect(rent.attributes('aria-pressed')).toBe('false');
    await taxes.trigger('click');
    await flushPromises();
    expect(summary()).toContain('Без категории');
    expect(saveCategory.mock.calls).toEqual([
      ['mail:2', { category: 'rent', expected_category: null }],
      ['mail:2', { category: 'taxes', expected_category: 'rent' }],
      ['mail:2', { category: null, expected_category: 'taxes' }],
    ]);
  });

  it('prevents double submission and premature downloads, then displays the current value on conflict', async () => {
    const pending = deferred<void>();
    saveCategory.mockReturnValueOnce(pending.promise);
    await startJournal();
    await button('Аренда').trigger('click');
    await button('Налоги').trigger('click');
    expect(saveCategory).toHaveBeenCalledOnce();
    expect(button('CSV для Excel').attributes('disabled')).toBeDefined();
    expect(wrapper.get('[role="toolbar"]').attributes('aria-busy')).toBe('true');
    list.mockResolvedValueOnce({ ...report, items: [{ ...expense, expense_category: 'taxes' }] });
    pending.reject(new Error('Категория уже изменилась'));
    await flushPromises();
    expect(wrapper.get('[role="alert"]').text()).toContain('Категория уже изменилась');
    expect(button('Налоги').attributes('aria-pressed')).toBe('true');
    expect(button('Аренда').attributes('aria-pressed')).toBe('false');
    expect(button('CSV для Excel').attributes('disabled')).toBeUndefined();
  });

  it('filters untagged expenses, shares the selection with CSV and clears it when switching to income', async () => {
    vi.useFakeTimers();
    await startJournal();
    const [direction, category] = wrapper.findAll('select');
    await category!.setValue('uncategorized');
    await vi.advanceTimersByTimeAsync(300);
    expect(list).toHaveBeenLastCalledWith(1, 50, undefined, undefined, 'expense', undefined, undefined, 'uncategorized');
    await category!.setValue('taxes');
    await vi.advanceTimersByTimeAsync(300);
    mail.exportManagerBankOperations.mockResolvedValueOnce('Категория расхода\r\nНалоги');
    await button('CSV для Excel').trigger('click');
    await flushPromises();
    expect(mail.exportManagerBankOperations).toHaveBeenCalledWith(undefined, undefined, 'expense', undefined, undefined, 'taxes');
    await direction!.setValue('income');
    await vi.advanceTimersByTimeAsync(300);
    expect(category!.element.value).toBe('');
    expect(list).toHaveBeenLastCalledWith(1, 50, undefined, undefined, 'income', undefined, undefined, undefined);
  });

  it('still identifies a conflicting save after the last untagged debit disappears', async () => {
    vi.useFakeTimers();
    list.mockResolvedValue({ ...report, items: [expense], total: 1 });
    await startJournal();
    await wrapper.findAll('select')[1]!.setValue('uncategorized');
    await vi.advanceTimersByTimeAsync(300);
    saveCategory.mockRejectedValueOnce({ status: 409, body: { detail: { message: 'Категория уже изменилась' } } });
    list.mockResolvedValueOnce({ ...report, items: [], total: 0, category_totals: [] });
    await button('Налоги').trigger('click');
    await flushPromises();
    expect(wrapper.find('[role="toolbar"]').exists()).toBe(false);
    expect(uiNotifications).toContainEqual(expect.objectContaining({
      variant: 'error', message: expect.stringMatching(/428.*Категория уже изменилась/),
    }));
  });

  it('moves an assigned expense out of the untagged filter and clamps the last page', async () => {
    vi.useFakeTimers();
    await startJournal();
    await wrapper.findAll('select')[1]!.setValue('uncategorized');
    await vi.advanceTimersByTimeAsync(300);
    await button('Вперёд').trigger('click');
    await flushPromises();
    list.mockResolvedValueOnce({ ...report, items: [], total: 50, page: 2 })
      .mockResolvedValueOnce({ ...report, items: [{ ...expense, key: 'mail:7', counterparty: 'Новый' }], total: 50 });
    await button('Аренда').trigger('click');
    await flushPromises();
    expect(list).toHaveBeenLastCalledWith(1, 50, undefined, undefined, 'expense', undefined, undefined, 'uncategorized');
    expect(wrapper.text()).toContain('Новый');
    expect(wrapper.text()).not.toContain('Арендодатель');
  });

  it('does not replace a newer filter with an old selection when a save completes late', async () => {
    vi.useFakeTimers();
    const pending = deferred<void>();
    saveCategory.mockReturnValueOnce(pending.promise);
    await startJournal();
    await button('Налоги').trigger('click');
    list.mockResolvedValue({ ...report, items: [income], category_totals: [], top_recipients: [] });
    await wrapper.get('select').setValue('income');
    await vi.advanceTimersByTimeAsync(300);
    pending.resolve();
    await flushPromises();
    expect(list).toHaveBeenLastCalledWith(1, 50, undefined, undefined, 'income', undefined, undefined, undefined);
    expect(wrapper.find('[role="toolbar"]').exists()).toBe(false);
    expect(wrapper.text()).not.toContain('Арендодатель');
  });

  it('keeps the previous selection on a failed write and permits a retry', async () => {
    list.mockResolvedValue({ ...report, items: [{ ...expense, expense_category: 'rent' }] });
    saveCategory.mockRejectedValueOnce(new Error('Не удалось сохранить категорию'));
    await startJournal();
    await button('Налоги').trigger('click');
    await flushPromises();
    expect(wrapper.get('[role="alert"]').text()).toContain('Не удалось сохранить категорию');
    expect(button('Аренда').attributes('aria-pressed')).toBe('true');
    list.mockResolvedValue({ ...report, items: [{ ...expense, expense_category: 'taxes' }] });
    await button('Налоги').trigger('click');
    await flushPromises();
    expect(button('Налоги').attributes('aria-pressed')).toBe('true');
    expect(wrapper.find('[role="alert"]').exists()).toBe(false);
    expect(saveCategory).toHaveBeenCalledTimes(2);
  });

  it('validates ranges and currency before loading or exporting', async () => {
    vi.useFakeTimers();
    await startJournal();
    await wrapper.get('#bank-start').setValue('2026-05-02');
    await wrapper.get('#bank-end').setValue('2026-05-01');
    await wrapper.get('input[list="bank-currencies"]').setValue('123');
    await vi.advanceTimersByTimeAsync(350);
    expect(wrapper.text()).toContain('не раньше начала');
    expect(wrapper.text()).toContain('три латинские буквы');
    expect(wrapper.find('table').exists()).toBe(false);
    expect(wrapper.text()).not.toContain('CSV для Excel');
    expect(list).toHaveBeenCalledTimes(1);
  });

  it.each(['resolve', 'reject'])('drops a stale %s during the next debounce and keeps the latest summary', async outcome => {
    vi.useFakeTimers();
    const old = deferred<BankOperationListResponse>();
    list.mockReturnValueOnce(old.promise).mockResolvedValueOnce({ ...report, items: [expense], top_recipients: [] });
    await startJournal();
    await wrapper.get('input[type="search"]').setValue('Аренда');
    if (outcome === 'resolve') old.resolve(report);
    else old.reject(new Error('Предыдущая ошибка'));
    await flushPromises();
    expect(wrapper.text()).toContain('Загружаем операции');
    expect(wrapper.text()).not.toContain('Предыдущая ошибка');
    expect(wrapper.text()).not.toContain('Крупный получатель');
    await vi.advanceTimersByTimeAsync(300);
    expect(wrapper.text()).toContain('Арендодатель');
    expect(wrapper.text()).not.toContain('Крупный получатель');
  });

  it('cancels the older read and rejects its late results after a newer filter completes', async () => {
    vi.useFakeTimers();
    const old = deferred<BankOperationListResponse>();
    const cancel = vi.fn();
    list.mockReturnValueOnce(Object.assign(old.promise, { cancel }))
      .mockResolvedValueOnce({ ...report, items: [expense], top_recipients: [], totals: [report.totals[1]] });
    await startJournal();
    await wrapper.get('select').setValue('expense');
    expect(cancel).toHaveBeenCalledOnce();
    await vi.advanceTimersByTimeAsync(300);
    old.resolve(report);
    await flushPromises();
    expect(wrapper.text()).toContain('Арендодатель');
    expect(wrapper.text()).not.toContain('Заказчик');
    expect(wrapper.text()).not.toContain('OUR-BYN');
    expect(wrapper.text()).not.toContain('Крупный получатель');
  });

  it('does not download an obsolete export and allows retry when the current request fails', async () => {
    vi.useFakeTimers();
    await startJournal();
    const old = deferred<string>();
    mail.exportManagerBankOperations.mockReturnValueOnce(old.promise);
    await button('CSV для Excel').trigger('click');
    list.mockRejectedValueOnce(new Error('Нет связи'));
    await wrapper.get('select').setValue('income');
    old.resolve('old data');
    await vi.advanceTimersByTimeAsync(300);
    expect(downloadCsv).not.toHaveBeenCalled();
    expect(wrapper.get('[role="alert"]').text()).toContain('Нет связи');
    await button('Повторить').trigger('click');
    await flushPromises();
    expect(wrapper.text()).toContain('Крупный получатель');
  });
});
