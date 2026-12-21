import { Blob as NativeBlob } from 'node:buffer';
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import MailDraftEditor from '../src/components/mail/MailDraftEditor.vue';
import MailMessageContent from '../src/components/mail/MailMessageContent.vue';
import MailView from '../src/views/MailView.vue';
import { downloadInvitationOriginal, mailApi, type MailMessage } from '../src/services/mail-workspace-api';
import { startManagerNavigation } from '../src/services/manager-navigation-history';
import { canNavigateAway } from '../src/services/unsaved-navigation-guard';
import { CancelablePromise, ManagerMailService, type MailTenderPreview, type ManagerTenderEvidenceJob } from '../src/client';
import { managerSession } from '../src/services/manager-session';
import OrderEmailHistory from '../src/components/orders/OrderEmailHistory.vue';

const account = { id: 'system', email: 'office@example.com', name: 'Компания', signature: 'С уважением, Компания' };
const draft = (overrides: Partial<MailMessage> = {}): MailMessage => ({ id: 80, version: 1, status: 'draft', folder: 'drafts', account_id: 'system', sender_email: account.email, sender_name: account.name, to: [], cc: [], bcc: [], subject: '', body_text: '', attachments: [], order_id: null, customer_id: null, manager_url: '/manager/mail?emailId=80', error: null, created_at: '2026-10-13T10:00:00Z', updated_at: '2026-10-13T10:00:00Z', sent_at: null, confirmed_version: null, content_hash: 'sha256-approved', csrf_token: 'csrf-preview', ...overrides });
let wrapper: VueWrapper | undefined;
const button = (text: string) => wrapper!.findAll('button').find(item => item.text() === text)!;

const currentHref = () => window.location.pathname + window.location.search;
let stopNavigation: (() => void) | undefined;
function mountMailbox(orderId?: number) {
  const updateLocation = (location: string) => { void wrapper!.setProps({ location }); };
  stopNavigation = startManagerNavigation(updateLocation, currentHref);
  return mount(MailView, { attachTo: document.body, props: { orderId, location: currentHref(), 'onUpdate:location': updateLocation } });
}

beforeEach(() => {
  window.history.replaceState({}, '', '/manager/mail');
  vi.spyOn(mailApi, 'accounts').mockResolvedValue({ items: [account] });
  vi.spyOn(mailApi, 'list').mockResolvedValue({ items: [], total: 0, page: 1, limit: 30 });
  vi.spyOn(mailApi, 'update').mockImplementation(async (_id, version, fields) => draft({ ...fields, version: version + 1 }));
  vi.spyOn(mailApi, 'get').mockResolvedValue(draft());
  vi.spyOn(mailApi, 'create').mockResolvedValue(draft());
  vi.spyOn(mailApi, 'preview').mockResolvedValue(draft());
  vi.spyOn(mailApi, 'approve').mockResolvedValue(draft({ confirmed_version: 1 }));
  vi.spyOn(mailApi, 'send').mockResolvedValue(draft({ status: 'sent', folder: 'outbox' }));
});
afterEach(() => { stopNavigation?.(); stopNavigation = undefined; wrapper?.unmount(); wrapper = undefined; vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe('server-backed mail drafts', () => {
  it('saves an unfinished draft without recipients or links before navigation and never sends it', async () => {
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    await wrapper.get('input[aria-label="Тема"]').setValue('Запрос A2E200-AI38-01');
    expect(await canNavigateAway()).toBe(true);
    expect(mailApi.update).toHaveBeenCalledWith(80, 1, expect.objectContaining({ to: [], subject: 'Запрос A2E200-AI38-01', order_id: null, customer_id: null }));
    expect(wrapper.get('[data-testid="mail-save-state"]').text()).toContain('Сохранено · версия 2');
    expect(mailApi.send).not.toHaveBeenCalled();
  });

  it('autosaves changes and keeps a second edit made during the first save', async () => {
    let finish!: (result: MailMessage) => void;
    vi.mocked(mailApi.update).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    await wrapper.get('input[aria-label="Тема"]').setValue('Первая тема');
    const navigation = canNavigateAway();
    await flushPromises();
    await wrapper.get('textarea[aria-label="Текст"]').setValue('Последующий текст');
    finish(draft({ version: 2, subject: 'Первая тема' }));
    expect(await navigation).toBe(true);
    expect(mailApi.update).toHaveBeenNthCalledWith(2, 80, 2, expect.objectContaining({ body_text: 'Последующий текст' }));
    expect(wrapper.get('textarea').element.value).toBe('Последующий текст');
  });

  it('autosaves an unfinished draft without a manual save click', async () => {
    vi.useFakeTimers();
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    await wrapper.get('textarea').setValue('Ещё не законченное письмо');
    await vi.advanceTimersByTimeAsync(650);
    expect(mailApi.update).toHaveBeenCalledOnce();
    expect(mailApi.send).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain('Сохранено · версия 2');
  });

  it('keeps local text after a version conflict and blocks navigation and send', async () => {
    vi.mocked(mailApi.update).mockRejectedValue({ status: 409 });
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    await wrapper.get('textarea').setValue('Моя правка');
    expect(await canNavigateAway()).toBe(false);
    expect(wrapper.text()).toContain('Черновик изменён в другом окне или ChatGPT');
    expect(wrapper.get('textarea').element.value).toBe('Моя правка');
    expect(button('Отправить письмо').attributes('disabled')).toBeDefined();
    expect(mailApi.approve).not.toHaveBeenCalled();
    expect(mailApi.send).not.toHaveBeenCalled();
  });

  it('requires reviewing every recipient, full body and attachments before explicit send', async () => {
    const ready = draft({ to: ['supplier@example.com'], cc: ['copy@example.com'], bcc: ['private@example.com'], subject: 'A2E200-AI38-01', body_text: 'Полный текст\nПоследняя строка', attachments: [{ id: 9, filename: 'specification.pdf', mime_type: 'application/pdf', size: 123, sha256: 'file-hash', available: true, download_url: '/api/manager/mail/drafts/80/attachments/9' }] });
    vi.mocked(mailApi.preview).mockResolvedValue(ready);
    wrapper = mount(MailDraftEditor, { props: { initial: ready, accounts: [account] } });
    expect(wrapper.get('input[aria-label="Копия"]').element.value).toBe('copy@example.com');
    expect(wrapper.get('input[aria-label="Скрытая копия"]').element.value).toBe('private@example.com');
    expect(wrapper.get('textarea').element.value).toContain('Последняя строка');
    expect(wrapper.text()).toContain('specification.pdf');
    await button('Отправить письмо').trigger('click');
    await flushPromises();
    expect(mailApi.approve).toHaveBeenCalledWith(80, 1, 'sha256-approved', 'csrf-preview');
    expect(mailApi.send).toHaveBeenCalledOnce();
    expect(mailApi.send).toHaveBeenCalledWith(80, 1, expect.any(String), 'csrf-preview');
    expect(wrapper.text()).toContain('Принято почтовым сервером');
  });

  it('rejects a changed preview and a stale approval without sending', async () => {
    vi.mocked(mailApi.preview).mockResolvedValue(draft({ version: 2 }));
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    await button('Отправить письмо').trigger('click');
    await flushPromises();
    expect(wrapper.text()).toContain('Конфликт изменений');
    expect(mailApi.approve).not.toHaveBeenCalled();
    expect(mailApi.send).not.toHaveBeenCalled();
  });

  it('stores exact-version Manager approval for MCP without sending', async () => {
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    await button('Проверить для ChatGPT').trigger('click');
    await flushPromises();
    await button('Подтвердить для ChatGPT').trigger('click');
    await flushPromises();
    expect(mailApi.approve).toHaveBeenCalledWith(80, 1, 'sha256-approved', 'csrf-preview');
    expect(mailApi.send).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain('Версия 1 подтверждена и ещё не отправлена');
    await wrapper.get('textarea').setValue('Изменённое письмо');
    expect(wrapper.text()).not.toContain('Версия 1 подтверждена и ещё не отправлена');
  });

  it('does not send if the exact preview approval becomes stale', async () => {
    vi.mocked(mailApi.approve).mockRejectedValue({ status: 409 });
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    await button('Отправить письмо').trigger('click');
    await flushPromises();
    expect(mailApi.send).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain('Конфликт изменений');
  });

  it('ignores a double click while confirmation is in progress', async () => {
    let finish!: (result: MailMessage) => void;
    vi.mocked(mailApi.approve).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    const sendButton = button('Отправить письмо');
    await sendButton.trigger('click');
    await sendButton.trigger('click');
    await flushPromises();
    expect(mailApi.approve).toHaveBeenCalledOnce();
    finish(draft({ confirmed_version: 1 }));
    await flushPromises();
    expect(mailApi.send).toHaveBeenCalledOnce();
  });

  it('does not blindly resend when the send response is lost', async () => {
    vi.mocked(mailApi.send).mockRejectedValue(new TypeError('Connection lost'));
    vi.mocked(mailApi.get).mockRejectedValue(new TypeError('Connection lost'));
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    await button('Отправить письмо').trigger('click');
    await flushPromises();
    expect(wrapper.text()).toContain('Повторная отправка может создать дубликат');
    expect(button('Отправить письмо').attributes('disabled')).toBeDefined();
    await button('Проверить статус').trigger('click');
    await flushPromises();
    expect(mailApi.send).toHaveBeenCalledOnce();
  });

  it('shows status inspection when a send fence returns a conflict after an unknown attempt', async () => {
    vi.mocked(mailApi.send).mockRejectedValue({ status: 409 });
    vi.mocked(mailApi.get).mockResolvedValue(draft({ status: 'unknown', folder: 'outbox' }));
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    await button('Отправить письмо').trigger('click'); await flushPromises();
    expect(button('Проверить статус')).toBeDefined();
    expect(wrapper.text()).not.toContain('заменит текст в форме');
    expect(mailApi.send).toHaveBeenCalledOnce();
  });

  it('rejects a same-version preview with different visible content or sender', async () => {
    for (const changed of [{ body_text: 'Невидимая подмена' }, { sender_email: 'other@example.test' }, { attachments: [{ id: 90, filename: 'other.pdf', size: 4, sha256: 'new', available: true, mime_type: 'application/pdf', download_url: null }] }]) {
      vi.mocked(mailApi.preview).mockResolvedValue(draft(changed));
      wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
      await button('Отправить письмо').trigger('click'); await flushPromises();
      expect(wrapper.text()).toContain('Конфликт изменений');
      expect(mailApi.approve).not.toHaveBeenCalled(); expect(mailApi.send).not.toHaveBeenCalled();
      wrapper.unmount(); wrapper = undefined;
    }
  });

  it('saves the final visible edit before exact-version approval and send', async () => {
    vi.mocked(mailApi.preview).mockResolvedValue(draft({ version: 2, subject: 'Последняя видимая тема' }));
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    await wrapper.get('input[aria-label="Тема"]').setValue('Последняя видимая тема');
    await button('Отправить письмо').trigger('click'); await flushPromises();
    expect(mailApi.update).toHaveBeenCalledOnce();
    expect(mailApi.approve).toHaveBeenCalledWith(80, 2, 'sha256-approved', 'csrf-preview');
    expect(mailApi.send).toHaveBeenCalledWith(80, 2, expect.any(String), 'csrf-preview');
  });

  it('applies background wording only before any manual text edit and on the same version', async () => {
    wrapper = mount(MailDraftEditor, { props: { initial: draft({ body_text: 'Исходный текст' }), accounts: [account] } });
    (wrapper.vm as any).applySuggestion({ version: 2, subject: 'Чужая версия', body_text: 'Не подставлять' });
    expect(wrapper.get('textarea').element.value).toBe('Исходный текст');
    await wrapper.get('textarea').setValue('Мой текст');
    await wrapper.get('textarea').setValue('Исходный текст');
    (wrapper.vm as any).applySuggestion({ version: 1, subject: 'Тема ИИ', body_text: 'Новый текст ИИ' });
    expect(wrapper.get('textarea').element.value).toBe('Исходный текст');
  });

  it('autosaves accepted background wording without blocking opening or sending', async () => {
    vi.useFakeTimers();
    wrapper = mount(MailDraftEditor, { props: { initial: draft({ body_text: 'Исходный текст' }), accounts: [account] } });
    expect(button('Отправить письмо').attributes('disabled')).toBeUndefined();
    (wrapper.vm as any).applySuggestion({ version: 1, subject: 'Тема', body_text: 'Живой вводный абзац' });
    await vi.advanceTimersByTimeAsync(650);
    expect(mailApi.update).toHaveBeenCalledWith(80, 1, expect.objectContaining({ body_text: 'Живой вводный абзац' }));
  });

  it('persists the current edit before uploading attachment bytes with the new version', async () => {
    vi.spyOn(mailApi, 'upload').mockResolvedValue(draft({ version: 3, attachments: [{ id: 9, filename: 'specification.pdf', mime_type: 'application/pdf', size: 12, sha256: 'hash', download_url: null, available: true }] }));
    wrapper = mount(MailDraftEditor, { props: { initial: draft(), accounts: [account] } });
    await wrapper.get('input[aria-label="Тема"]').setValue('Запрос');
    const file = new File(['%PDF-test'], 'specification.pdf', { type: 'application/pdf' });
    const input = wrapper.get('input[type="file"]');
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true });
    await input.trigger('change');
    await flushPromises();
    expect(mailApi.upload).toHaveBeenCalledWith(80, 2, file);
    expect(wrapper.text()).toContain('specification.pdf');
    expect(mailApi.send).not.toHaveBeenCalled();
  });
});

describe('standalone mailbox', () => {
  it.each(['button', 'history'])('restores a filtered list entry and its scroll position with %s Back', async mode => {
    const href = '/manager/mail/drafts?q=invoice&status=draft&orderId=42&page=2';
    window.history.replaceState({}, '', href);
    vi.mocked(mailApi.list).mockResolvedValue({ items: [draft()], total: 45, page: 2, limit: 30 });
    const scroll = vi.spyOn(window, 'scrollTo').mockImplementation(() => {});
    wrapper = mountMailbox();
    await flushPromises();
    const listEntry = window.history.state.managerNavigation.id;
    vi.stubGlobal('scrollY', 420);
    await wrapper.get('button[data-mail-id="80"]').trigger('click');
    await flushPromises();
    expect(wrapper.find('[aria-label="Редактор черновика"]').exists()).toBe(true);
    expect(window.history.state.managerNavigation.id).not.toBe(listEntry);
    vi.stubGlobal('scrollY', 0);
    if (mode === 'history') window.history.back();
    else await button('Назад к письмам').trigger('click');
    await vi.waitFor(() => expect(scroll).toHaveBeenLastCalledWith(0, 420));
    expect(currentHref()).toBe(href);
    expect(window.history.state.managerNavigation.id).toBe(listEntry);
    expect(mailApi.list).toHaveBeenLastCalledWith({ folder: 'drafts', q: 'invoice', status: 'draft', order_id: 42, page: 2, limit: 30 });
    expect(document.activeElement).toBe(wrapper.get('button[data-mail-id="80"]').element);
  });

  it('fetches a linked message independently of the list and lets the user retry in the open pane', async () => {
    window.history.replaceState({}, '', '/manager/mail?emailId=80');
    vi.mocked(mailApi.accounts).mockImplementation(() => new Promise(() => {}));
    vi.mocked(mailApi.list).mockImplementation(() => new Promise(() => {}));
    vi.mocked(mailApi.get).mockRejectedValueOnce(new Error('Ошибка чтения'));
    wrapper = mountMailbox();
    expect(wrapper.get('[aria-label="Открытое письмо"]').text()).toContain('Загружаем письмо');
    await flushPromises();
    expect(wrapper.get('[aria-label="Открытое письмо"] [role="alert"]').text()).toContain('Ошибка чтения');
    await button('Повторить').trigger('click');
    await flushPromises();
    expect(wrapper.get('[aria-label="Редактор черновика"]').text()).toContain('Черновик #80');
    await button('Назад к письмам').trigger('click');
    await flushPromises();
    expect(currentHref()).toBe('/manager/mail/drafts');
  });

  it('retries order compose with the same command key and consumes the compose link on success', async () => {
    window.history.replaceState({}, '', '/manager/mail/?orderId=42&customerId=17&compose=1');
    vi.mocked(mailApi.create).mockRejectedValueOnce(new Error('Ответ потерян'));
    wrapper = mountMailbox();
    await flushPromises();
    await button('Повторить').trigger('click');
    await flushPromises();
    const calls = vi.mocked(mailApi.create).mock.calls;
    expect(calls).toHaveLength(2);
    expect(calls[0]).toEqual([{ account_id: 'system', order_id: 42, customer_id: 17 }, expect.any(String)]);
    expect(calls[1]).toEqual(calls[0]);
    expect(currentHref()).toBe('/manager/mail/drafts?orderId=42&emailId=80');
    expect(mailApi.send).not.toHaveBeenCalled();
  });

  it('keeps focus in the search interaction and counts only applied filters', async () => {
    wrapper = mountMailbox();
    await flushPromises();
    const toggle = wrapper.get('button[aria-controls="mail-filters"]');
    await toggle.trigger('click');
    const input = wrapper.get('input[type="search"]');
    expect(document.activeElement).toBe(input.element);
    await input.setValue('unapplied');
    await input.trigger('keydown.esc');
    expect(document.activeElement).toBe(toggle.element);
    expect(toggle.attributes('aria-label')).toBe('Поиск и фильтры');
    await toggle.trigger('click');
    expect((input.element as HTMLInputElement).value).toBe('');
    await input.setValue('запрос');
    await wrapper.get('form').trigger('submit');
    await flushPromises();
    expect(toggle.attributes('aria-label')).toContain('активно: 1');
    expect(document.activeElement).toBe(toggle.element);
    await toggle.trigger('click');
    await button('Сбросить фильтры').trigger('click');
    await flushPromises();
    expect(currentHref()).toBe('/manager/mail/inbox');
    expect(toggle.attributes('aria-expanded')).toBe('false');
    expect(document.activeElement).toBe(toggle.element);
  });

  it('replies to Reply-To and keeps threading and the complete detail body', async () => {
    window.history.replaceState({}, '', '/manager/mail?emailId=-7');
    vi.mocked(mailApi.get).mockResolvedValue(draft({ id: -7, folder: 'inbox', status: 'received',
      sender_email: 'no-reply@example.test', reply_to: ['sales@example.test'], message_id: '<parent@example.test>',
      references: ['<root@example.test>'], body_text: 'Long full body\nFinal detail line' }));
    wrapper = mountMailbox();
    await flushPromises();
    await button('Ответить').trigger('click');
    await flushPromises();
    expect(mailApi.get).toHaveBeenCalledWith(-7);
    expect(mailApi.create).toHaveBeenCalledWith(expect.objectContaining({
      to: ['sales@example.test'], in_reply_to: '<parent@example.test>',
      references: ['<root@example.test>', '<parent@example.test>'],
      body_text: expect.stringContaining('> Final detail line'),
    }), expect.any(String));
  });

  it('uses the original mailbox even when a different account is listed first', async () => {
    window.history.replaceState({}, '', '/manager/mail/inbox?emailId=-7');
    vi.mocked(mailApi.accounts).mockResolvedValue({ items: [{ ...account, id: 'alternate' }, account] });
    vi.mocked(mailApi.get).mockResolvedValue(draft({ id: -7, folder: 'inbox', status: 'received' }));
    wrapper = mountMailbox();
    await flushPromises();
    await button('Ответить').trigger('click');
    await flushPromises();
    expect(mailApi.create).toHaveBeenCalledWith(expect.objectContaining({ account_id: 'system' }), expect.any(String));
    expect(mailApi.send).not.toHaveBeenCalled();
  });

  it('does not silently substitute another account on a tender reply', async () => {
    window.history.replaceState({}, '', '/manager/mail/inbox?emailId=-7');
    vi.mocked(mailApi.get).mockResolvedValue(draft({ id: -7, folder: 'inbox', status: 'received', account_id: 'closed',
      tender_invitations: [{ procedure: 'auc56', external_id: '56', display_number: 'auc00056' }] }));
    wrapper = mountMailbox();
    await flushPromises();
    expect(wrapper.text()).toContain('Аккаунт исходного письма недоступен');
    expect(button('Ответить').attributes('disabled')).toBeDefined();
    expect(button('Ответить по закупке').attributes('disabled')).toBeDefined();
    expect(mailApi.create).not.toHaveBeenCalled();
  });

  it('opens a threaded reply on the first click and creates its draft inside the same order', async () => {
    window.history.replaceState({}, '', '/manager/orders/42?section=correspondence');
    const reply = draft({ id: -7, folder: 'inbox', status: 'received', order_id: 42,
      sender_email: 'customer@example.test', subject: 'Ответ', message_id: '<reply@example.test>',
      attachments: [{ id: 9, filename: 'plan.pdf', size: 12, available: true, mime_type: 'application/pdf', sha256: 'hash' }] });
    vi.mocked(mailApi.list).mockResolvedValue({ items: [reply], total: 1, page: 1, limit: 30 });
    vi.mocked(mailApi.get).mockResolvedValue(reply);
    vi.mocked(mailApi.create).mockResolvedValue(draft({ order_id: 42 }));
    wrapper = mountMailbox(42);
    await flushPromises();
    expect(mailApi.list).toHaveBeenCalledWith(expect.objectContaining({ folder: 'inbox', order_id: 42 }));
    await wrapper.get('[data-mail-id="-7"]').trigger('click');
    await flushPromises();
    expect(window.location.pathname).toBe('/manager/orders/42');
    expect(wrapper.get('[aria-label="Открытое письмо"]').text()).toContain('plan.pdf');
    await button('Ответить').trigger('click');
    await flushPromises();
    expect(mailApi.create).toHaveBeenCalledWith(expect.objectContaining({ order_id: 42, in_reply_to: '<reply@example.test>' }), expect.any(String));
    expect(wrapper.findComponent(MailDraftEditor).exists()).toBe(true);
    expect(currentHref()).toContain('emailId=80');
    expect(mailApi.send).not.toHaveBeenCalled();
  });

  it('rejects a direct link to a second order sharing the recipient', async () => {
    window.history.replaceState({}, '', '/manager/orders/42?section=correspondence&orderId=43&emailId=80');
    vi.mocked(mailApi.get).mockResolvedValue(draft({ order_id: 43, subject: 'Чужая тема', to: ['customer@example.test'] }));
    wrapper = mountMailbox(42);
    await flushPromises();
    expect(wrapper.text()).not.toContain('Чужая тема');
    expect(wrapper.findComponent(MailDraftEditor).exists()).toBe(false);
    expect(mailApi.list).toHaveBeenCalledWith(expect.objectContaining({ order_id: 42 }));
  });

  it('shows active and uncertain send results in order history without offering a blind retry', async () => {
    vi.spyOn(ManagerMailService, 'listManagerOrderOutgoingEmails').mockResolvedValue({ items: [
      { id: 80, status: 'sending', created_at: '2026-10-13T10:00:00Z', subject: 'Документы', recipient_email: 'client@example.com' },
      { id: 81, status: 'unknown', created_at: '2026-10-13T11:00:00Z', subject: 'Результат требует проверки', recipient_email: 'client@example.com' },
    ], total: 2, page: 1, limit: 8 });
    const retry = vi.spyOn(ManagerMailService, 'retryManagerOutgoingEmail');
    wrapper = mount(OrderEmailHistory, { props: { orderId: 42 } });
    await flushPromises();
    await wrapper.get('button[aria-expanded]').trigger('click');
    expect(wrapper.text()).toContain('Отправляется');
    expect(wrapper.text()).toContain('Результат требует проверки');
    expect(wrapper.text()).toContain('Письмо могло быть принято сервером');
    expect(wrapper.findAll('button').some(item => /Повторить|Retry/.test(item.text()))).toBe(false);
    window.history.replaceState({}, '', '/manager/orders/42?proposalId=27&section=documents');
    await wrapper.findAll('article')[1]!.trigger('click');
    expect(window.location.pathname + window.location.search).toBe('/manager/mail/outbox?orderId=42&emailId=81');
    expect(retry).not.toHaveBeenCalled();
  });

  it('loads inbox mail from the existing mailbox only after an explicit refresh', async () => {
    vi.spyOn(mailApi, 'sync').mockResolvedValue({ processed: 1, captured: 1, skipped: 0 });
    wrapper = mountMailbox();
    await flushPromises();
    expect(mailApi.sync).not.toHaveBeenCalled();
    await button('Обновить почту').trigger('click');
    await flushPromises();
    expect(mailApi.sync).toHaveBeenCalledOnce();
    expect(wrapper.text()).toContain('Загружено новых писем: 1.');
    expect(mailApi.create).not.toHaveBeenCalled();
  });
  it('opens an MCP draft deep link and edits it through the same server draft', async () => {
    window.history.replaceState({}, '', '/manager/mail?emailId=80');
    wrapper = mountMailbox();
    await flushPromises();
    expect(mailApi.get).toHaveBeenCalledWith(80);
    await wrapper.get('input[aria-label="Тема"]').setValue('Правка из Manager');
    await button('Сохранить черновик').trigger('click');
    await flushPromises();
    expect(mailApi.update).toHaveBeenCalledWith(80, 1, expect.objectContaining({ subject: 'Правка из Manager' }));
  });

  it('creates a mail draft without requiring an order or customer', async () => {
    wrapper = mountMailbox();
    await flushPromises();
    await button('Новое письмо').trigger('click');
    await flushPromises();
    expect(mailApi.create).toHaveBeenCalledWith({ account_id: 'system' }, expect.any(String));
    expect(wrapper.find('input[aria-label="Кому"]').exists()).toBe(true);
    expect(mailApi.send).not.toHaveBeenCalled();
  });

  it('renders message content as data and makes unavailable historic files explicit', () => {
    wrapper = mount(MailMessageContent, { props: { message: draft({ status: 'received', folder: 'inbox', body_text: '<script>alert(1)</script><img src="https://tracker.test/pixel">', attachments: [{ id: null, filename: 'old.pdf', mime_type: 'application/pdf', size: 100, sha256: null, available: false, download_url: null }] }) } });
    expect(wrapper.find('script').exists()).toBe(false);
    expect(wrapper.find('img').exists()).toBe(false);
    expect(wrapper.find('iframe').exists()).toBe(false);
    expect(wrapper.text()).toContain('<script>alert(1)</script>');
    expect(wrapper.text()).toContain('Файл не сохранён; повторная отправка недоступна');
  });

  it('keeps the legacy outbox URL and searches the selected folder', async () => {
    window.history.replaceState({}, '', '/manager/mail/outbox?orderId=42');
    wrapper = mountMailbox();
    await flushPromises();
    expect(mailApi.list).toHaveBeenCalledWith(expect.objectContaining({ folder: 'outbox', order_id: 42 }));
    await wrapper.get('button[aria-controls="mail-filters"]').trigger('click');
    await wrapper.get('input[type="search"]').setValue('A2E200-AI38-01');
    await wrapper.get('form').trigger('submit');
    await flushPromises();
    expect(mailApi.list).toHaveBeenLastCalledWith(expect.objectContaining({ folder: 'outbox', q: 'A2E200-AI38-01', page: 1, limit: 30 }));
  });

  it('does not carry an outgoing status into the inbox where it would hide all messages', async () => {
    window.history.replaceState({}, '', '/manager/mail/outbox?status=sent');
    wrapper = mountMailbox();
    await flushPromises();
    await button('Входящие').trigger('click');
    await flushPromises();
    expect(mailApi.list).toHaveBeenLastCalledWith(expect.objectContaining({ folder: 'inbox', status: undefined }));
  });
});

const invitation = { procedure: 'auc123', external_id: '123', display_number: 'auc000123' };
const linked = { procedure: 'request-456', external_id: '456', url: 'https://goszakupki.by/request/view/456' };
const received = draft({
  id: -7, folder: 'inbox', status: 'received', subject: 'Приглашение', account_id: 'company',
  sender_email: 'info@example.test', reply_to: ['buyer@example.test'], message_id: '<invite@example.test>',
  references: ['<first@example.test>'], body_text: 'Приглашаем принять участие в закупке auc000123.',
  tender_invitations: [linked, invitation],
});
const inventory: MailTenderPreview = {
  ...invitation, title: 'Монтаж', source_url: 'https://goszakupki.by/auction/view/123',
  documents: [{ id: 'a', name: 'ТЗ.pdf' }], document_inventory_complete: true,
};
function response<T>(value: T) {
  return new CancelablePromise<T>(resolve => resolve(value));
}

describe('Tender invitations in a received message', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/manager/mail/inbox?emailId=-7');
    managerSession.auth.value = { tenant_id: 1, storefront_id: 1, username: 'test', status: 'active',
      is_platform_owner: true, is_system_tenant: true };
    vi.mocked(mailApi.get).mockResolvedValue(received);
    vi.mocked(mailApi.accounts).mockResolvedValue({ items: [account, { ...account, id: 'company' }] });
    vi.spyOn(ManagerMailService, 'getManagerMailTenderPreview').mockReturnValue(response(inventory));
    vi.spyOn(ManagerMailService, 'startManagerMailTenderEvidenceJob').mockReturnValue(
      response<ManagerTenderEvidenceJob>({ job_id: 'job', status: 'reading', processed: 0, total: 1 }));
  });
  afterEach(() => { managerSession.auth.value = null; });

  it('reads only the selected invitation on demand and validates the original download path', async () => {
    vi.useFakeTimers();
    const poll = vi.spyOn(ManagerMailService, 'getManagerMailTenderEvidenceJob').mockReturnValue(
      response<ManagerTenderEvidenceJob>({
        job_id: 'job', status: 'completed', processed: 1, total: 1, report: {
          documents: [{ document_id: 'a', filename: 'ТЗ.pdf', status: 'complete', origin: 'source' }],
          document_coverage_complete: true, unselected_count: 0, analysis_status: 'completed',
          findings: [{ kind: 'work_scope', value: 'Монтаж', confidence: 'high',
            evidence: { document_id: 'a', filename: 'ТЗ.pdf', quote: 'Установить 2 блока', start: 0, end: 18 } }],
        },
      }),
    );
    wrapper = mountMailbox();
    await flushPromises();
    const panel = wrapper.get('[aria-label="Закупка auc000123"]');
    expect(wrapper.get('[aria-label="Закупка №456"] a').attributes('href')).toBe(linked.url);
    expect(ManagerMailService.getManagerMailTenderPreview).not.toHaveBeenCalled();
    await panel.findAll('button').find(b => b.text() === 'Изучить документы')!.trigger('click');
    await flushPromises();
    expect(ManagerMailService.getManagerMailTenderPreview).toHaveBeenCalledExactlyOnceWith(-7, invitation.procedure);
    expect(ManagerMailService.startManagerMailTenderEvidenceJob).toHaveBeenCalledExactlyOnceWith(-7, invitation.procedure, { document_ids: ['a'] });
    expect(panel.get('[role="status"]').text()).toContain('Проверяем оригиналы');
    await vi.advanceTimersByTimeAsync(2500);
    await flushPromises();
    expect(poll).toHaveBeenCalledExactlyOnceWith(-7, invitation.procedure, 'job');
    expect(panel.get('a').attributes('href')).toBe(inventory.source_url);
    expect(panel.text()).toContain('Кратко по ТЗ');
    expect(panel.get('blockquote').text()).toContain('Установить 2 блока');
    vi.stubGlobal('Blob', NativeBlob);
    const fetchFile = vi.fn().mockResolvedValue(new Response('%PDF-test', {
      headers: { 'Content-Disposition': "attachment; filename*=UTF-8''%D0%A2%D0%97.docx", 'Content-Type': 'application/pdf' },
    }));
    vi.stubGlobal('fetch', fetchFile);
    vi.stubGlobal('URL', class extends URL { static createObjectURL = () => 'blob:test'; static revokeObjectURL = vi.fn(); });
    const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    await button('ТЗ.pdf').trigger('click');
    await flushPromises();
    expect(fetchFile).toHaveBeenCalledWith(expect.stringMatching(/\/api\/manager\/mail\/messages\/-7\/invitations\/auc123\/documents\/a$/), expect.any(Object));
    expect(fetchFile.mock.calls[0]?.[1].redirect).toBe('error');
    expect(download).toHaveBeenCalledOnce();
    expect(download.mock.instances[0]?.download).toBe('ТЗ.docx');
    expect(mailApi.create).not.toHaveBeenCalled();
    expect(mailApi.send).not.toHaveBeenCalled();
  });

  it.each([
    ['inline', 'application/pdf', '%PDF'],
    ['attachment; filename="test.pdf"', 'text/html', 'error'],
    ['attachment; filename="test.pdf"', 'application/octet-stream', '<html>error</html>'],
    ['attachment; filename="../test.pdf"', 'application/pdf', '%PDF'],
  ])('refuses invalid attachment %s with type %s', async (disposition, type, content) => {
    vi.stubGlobal('Blob', NativeBlob);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(content, {
      headers: { 'Content-Disposition': disposition, 'Content-Type': type },
    })));
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    await expect(downloadInvitationOriginal(-7, invitation.procedure, 'a', () => true)).rejects.toThrow('некорректный ответ');
    expect(click).not.toHaveBeenCalled();
  });

  it('suggests a precise link when a number could not be resolved', async () => {
    vi.mocked(ManagerMailService.getManagerMailTenderPreview).mockImplementationOnce(
      () => new CancelablePromise((_, reject) => reject({ status: 404 })),
    );
    wrapper = mountMailbox();
    await flushPromises();
    const panel = wrapper.get('[aria-label="Закупка auc000123"]');
    await panel.findAll('button').find(b => b.text() === 'Изучить документы')!.trigger('click');
    await flushPromises();
    expect(panel.get('[role="alert"]').text()).toContain('точную ссылку');
    expect(ManagerMailService.startManagerMailTenderEvidenceJob).not.toHaveBeenCalled();
  });

  it('creates only a neutral threaded draft for the selected procedure and original account', async () => {
    vi.useFakeTimers();
    vi.mocked(mailApi.create).mockImplementation(async fields => draft({ ...fields }));
    wrapper = mountMailbox();
    await flushPromises();
    const panel = wrapper.get('[aria-label="Закупка auc000123"]');
    await panel.findAll('button').find(b => b.text() === 'Ответить по закупке')!.trigger('click');
    await flushPromises();
    expect(mailApi.create).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
      account_id: 'company', to: ['buyer@example.test'], in_reply_to: '<invite@example.test>',
      references: ['<first@example.test>', '<invite@example.test>'], subject: 'Re: Приглашение',
      body_text: 'Здравствуйте!\n\nБлагодарим за приглашение по закупке auc000123.\n\ninfo@example.test писал(а):\n> Приглашаем принять участие в закупке auc000123.',
    }), expect.any(String));
    const editor = wrapper.get('textarea[aria-label="Текст"]');
    expect(editor.element.value).toContain('Благодарим за приглашение по закупке auc000123.');
    await editor.setValue('Наш вопрос по процедуре');
    await vi.advanceTimersByTimeAsync(650);
    await flushPromises();
    expect(mailApi.update).toHaveBeenCalledExactlyOnceWith(80, 1, expect.objectContaining({
      body_text: 'Наш вопрос по процедуре', account_id: 'company',
    }));
    expect(editor.element.value).toBe('Наш вопрос по процедуре');
    expect(ManagerMailService.getManagerMailTenderPreview).not.toHaveBeenCalled();
    expect(mailApi.send).not.toHaveBeenCalled();
    expect(mailApi.approve).not.toHaveBeenCalled();
  });

  it('distinguishes procedures sharing an ID and bounds the quoted reply within draft limits', async () => {
    const other = { ...linked, procedure: 'auction-456', url: 'https://goszakupki.by/auction/view/456' };
    vi.mocked(mailApi.get).mockResolvedValueOnce({ ...received, tender_invitations: [linked, other],
      subject: 'А'.repeat(998), body_text: 'Длинная переписка\n'.repeat(10_000) });
    wrapper = mountMailbox();
    await flushPromises();
    expect(wrapper.text()).toContain(other.url);
    expect(wrapper.text()).toContain(linked.url);
    const buttons = wrapper.findAll('button').filter(b => b.text() === 'Ответить по закупке');
    await buttons[1]!.trigger('click');
    await flushPromises();
    const fields = vi.mocked(mailApi.create).mock.calls[0]![0];
    expect(fields.body_text).toContain(other.url);
    expect(fields.body_text).not.toContain(linked.url);
    expect(fields.body_text).toHaveLength(100_000);
    expect(fields.subject).toHaveLength(998);
    expect(mailApi.send).not.toHaveBeenCalled();
  });

  it('discards the preview and pending analysis when opening another message about the same procedure', async () => {
    const pending = new CancelablePromise<ManagerTenderEvidenceJob>(() => {});
    vi.mocked(ManagerMailService.startManagerMailTenderEvidenceJob).mockReturnValueOnce(pending);
    wrapper = mountMailbox();
    await flushPromises();
    const panel = wrapper.get('[aria-label="Закупка auc000123"]');
    await panel.findAll('button').find(b => b.text() === 'Изучить документы')!.trigger('click');
    await flushPromises();
    expect(panel.text()).toContain('ТЗ.pdf');
    vi.mocked(mailApi.get).mockResolvedValueOnce({ ...received, id: -8, subject: 'Изменения закупки' });
    window.history.replaceState({}, '', '/manager/mail/inbox?emailId=-8');
    await wrapper.setProps({ location: currentHref() });
    await flushPromises();
    expect(pending.isCancelled).toBe(true);
    expect(wrapper.text()).toContain('Изменения закупки');
    expect(wrapper.text()).not.toContain('ТЗ.pdf');
    expect(ManagerMailService.getManagerMailTenderPreview).toHaveBeenCalledTimes(1);
  });

  it('rejects a mismatched preview and shows a confirmed empty inventory on retry', async () => {
    vi.mocked(ManagerMailService.getManagerMailTenderPreview)
      .mockReturnValueOnce(response({ ...inventory, source_url: 'https://outside.test/auction/view/123' }))
      .mockReturnValueOnce(response({ ...inventory, documents: [] }));
    wrapper = mountMailbox();
    await flushPromises();
    const panel = wrapper.get('[aria-label="Закупка auc000123"]');
    await panel.findAll('button').find(b => b.text() === 'Изучить документы')!.trigger('click');
    await flushPromises();
    expect(panel.get('[role="alert"]').text()).toContain('не совпадает');
    expect(panel.find('a').exists()).toBe(false);
    await button('Повторить проверку').trigger('click');
    await flushPromises();
    expect(panel.text()).toContain('нет приложенных файлов');
    expect(ManagerMailService.startManagerMailTenderEvidenceJob).not.toHaveBeenCalled();
  });

  it('keeps the original and invitation reply controls without owner access to document analysis', async () => {
    managerSession.auth.value = { ...managerSession.auth.value!, is_platform_owner: false };
    wrapper = mountMailbox();
    await flushPromises();
    expect(wrapper.text()).not.toContain('Изучить документы');
    expect(button('Ответить')).toBeDefined();
    expect(button('Ответить по закупке')).toBeDefined();
    expect(ManagerMailService.getManagerMailTenderPreview).not.toHaveBeenCalled();
  });
});
