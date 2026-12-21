import { parseContentDispositionFilename } from '../utils/content-disposition';
import { OpenAPI, type MailAccountResponse, type MailAttachmentResponse, type MailMessageResponse, type MailDraftCreatePayload, type MailOrderDraftPayload, type IncomingMailSyncResponse } from '../client';
import { request } from '../client/core/request';

export type MailFolder = MailMessageResponse['folder'];
// The server serializes Pydantic defaults. Keep their generated definitions as the source of truth.
export type MailAccount = Required<MailAccountResponse>;
export type MailAttachment = Required<MailAttachmentResponse>;
export type MailMessage = Omit<MailMessageResponse, 'attachments'> & Required<Pick<MailMessageResponse, 'to' | 'cc' | 'bcc' | 'subject' | 'body_text' | 'order_id' | 'customer_id'>> & { attachments: MailAttachment[] };
export type MailInvitation = NonNullable<MailMessage['tender_invitations']>[number];
export const invitationNumber = (item: MailInvitation) => item.display_number || `№${item.external_id}`;
export type MailDraftFields = MailDraftCreatePayload;
export type MailListFilters = { folder: MailFolder; page: number; limit: number; q?: string; status?: string; order_id?: number };
export const mailCommandKey = (): string => crypto.randomUUID();

export const mailApi = {
  sync(): Promise<IncomingMailSyncResponse> {
    return request(OpenAPI, { method: 'POST', url: '/api/manager/mail/sync', body: { limit: 50 }, mediaType: 'application/json', headers: { 'Idempotency-Key': mailCommandKey() } });
  },
  accounts(): Promise<{ items: MailAccount[] }> {
    return request(OpenAPI, { method: 'GET', url: '/api/manager/mail/accounts' });
  },
  list(filters: MailListFilters): Promise<{ items: MailMessage[]; total: number; page: number; limit: number }> {
    return request(OpenAPI, { method: 'GET', url: '/api/manager/mail/messages', query: filters });
  },
  get(id: number): Promise<MailMessage> {
    return request(OpenAPI, { method: 'GET', url: '/api/manager/mail/messages/{id}', path: { id } });
  },
  create(fields: MailDraftFields, key = mailCommandKey()): Promise<MailMessage> {
    return request(OpenAPI, { method: 'POST', url: '/api/manager/mail/drafts', body: fields, mediaType: 'application/json', headers: { 'Idempotency-Key': key } });
  },
  createOrderDraft(orderId: number, fields: MailOrderDraftPayload, transport: 'legacy' | 'native', key = mailCommandKey()): Promise<MailMessage> {
    return request(OpenAPI, { method: 'POST', url: transport === 'native' ? '/api/manager/document-system/orders/{order_id}/email/draft' : '/api/manager/mail/orders/{order_id}/draft', path: { order_id: orderId }, body: fields, mediaType: 'application/json', headers: { 'Idempotency-Key': key } });
  },
  suggest(id: number, version: number): Promise<{ version: number; subject: string; body_text: string }> {
    return request(OpenAPI, { method: 'POST', url: '/api/manager/mail/drafts/{id}/suggest', path: { id }, body: { expected_version: version }, mediaType: 'application/json' });
  },
  copy(id: number, expectedVersion: number, key = mailCommandKey()): Promise<MailMessage> {
    return request(OpenAPI, { method: 'POST', url: '/api/manager/mail/messages/{id}/copy', path: { id }, body: { expected_version: expectedVersion }, mediaType: 'application/json', headers: { 'Idempotency-Key': key } });
  },
  update(id: number, expectedVersion: number, fields: MailDraftFields, key = mailCommandKey()): Promise<MailMessage> {
    return request(OpenAPI, { method: 'PATCH', url: '/api/manager/mail/drafts/{id}', path: { id }, body: { ...fields, expected_version: expectedVersion }, mediaType: 'application/json', headers: { 'Idempotency-Key': key } });
  },
  remove(id: number, expectedVersion: number): Promise<void> {
    return request(OpenAPI, { method: 'DELETE', url: '/api/manager/mail/drafts/{id}', path: { id }, body: { expected_version: expectedVersion }, mediaType: 'application/json', headers: { 'Idempotency-Key': mailCommandKey() } });
  },
  upload(id: number, expectedVersion: number, file: File): Promise<MailMessage> {
    return request(OpenAPI, { method: 'POST', url: '/api/manager/mail/drafts/{id}/attachments', path: { id }, formData: { expected_version: expectedVersion, file }, headers: { 'Idempotency-Key': mailCommandKey() } });
  },
  removeAttachment(id: number, attachmentId: number, expectedVersion: number): Promise<MailMessage> {
    return request(OpenAPI, { method: 'DELETE', url: '/api/manager/mail/drafts/{id}/attachments/{attachment_id}', path: { id, attachment_id: attachmentId }, query: { expected_version: expectedVersion }, headers: { 'Idempotency-Key': mailCommandKey() } });
  },
  preview(id: number): Promise<MailMessage> {
    return request(OpenAPI, { method: 'GET', url: '/api/manager/mail/drafts/{id}/preview', path: { id } });
  },
  approve(id: number, expectedVersion: number, contentHash: string, csrfToken: string): Promise<MailMessage> {
    return request(OpenAPI, { method: 'POST', url: '/api/manager/mail/drafts/{id}/confirm', path: { id }, body: { expected_version: expectedVersion, content_hash: contentHash }, mediaType: 'application/json', headers: { 'Idempotency-Key': mailCommandKey(), 'X-Kitlane-Mail-Approval': 'manager-review', 'X-CSRF-Token': csrfToken } });
  },
  send(id: number, expectedVersion: number, key: string, csrfToken: string): Promise<MailMessage> {
    return request(OpenAPI, { method: 'POST', url: '/api/manager/mail/drafts/{id}/send', path: { id }, body: { expected_version: expectedVersion }, mediaType: 'application/json', headers: { 'Idempotency-Key': key, 'X-Kitlane-Mail-Approval': 'manager-review', 'X-CSRF-Token': csrfToken } });
  },
};

export const mailStatusLabel = (status: string) => ({ draft: 'Черновик', pending: 'Ожидает отправки', sending: 'Отправляется', sent: 'Принято почтовым сервером', failed: 'Ошибка отправки', unknown: 'Результат требует проверки', received: 'Получено' }[status] || status);

export async function downloadMailAttachment(attachment: MailAttachment) {
  if (!attachment.available || !attachment.download_url) throw new Error('Файл не сохранён. Повторить отправку с этим вложением нельзя.');
  return downloadMailFile(attachment.download_url, { filename: attachment.filename });
}

export function downloadInvitationOriginal(messageId: number, procedure: string, documentId: string, current: () => boolean) {
  if ([procedure, documentId].some(part => !part.trim() || part === '.' || part === '..')) {
    throw new Error('Недоступная ссылка на оригинал');
  }
  const path = `/api/manager/mail/messages/${messageId}/invitations/${encodeURIComponent(procedure)}/documents/${encodeURIComponent(documentId)}`;
  return downloadMailFile(path, { current });
}

async function invitationFilename(response: Response, blob: Blob) {
  const disposition = response.headers.get('Content-Disposition');
  const filename = parseContentDispositionFilename(disposition);
  if (!disposition || !/^attachment\s*;/i.test(disposition) || !filename || /[\\/\x00-\x1f\x7f]/.test(filename)
    || filename === '.' || filename === '..' || response.redirected || response.status !== 200 || !blob.size
    || /(?:html|json)/i.test(response.headers.get('Content-Type') || '')
    || /^\s*<(?:!doctype\s+html|html|head|body)\b/i.test(await blob.slice(0, 512).text())) {
    throw new Error('Вместо оригинала получен некорректный ответ. Проверьте файл на площадке.');
  }
  return filename;
}

async function downloadMailFile(path: string, source: { filename: string } | { current: () => boolean }) {
  // Never send credentials to an URL supplied by message content.
  const configuredBase = new URL(OpenAPI.BASE || window.location.origin, window.location.origin);
  const url = new URL(path, configuredBase);
  if (url.origin !== configuredBase.origin || !url.pathname.startsWith('/api/manager/mail/')) throw new Error('Недоступная ссылка на вложение');
  const options = { method: 'GET' as const, url: url.pathname };
  const token = typeof OpenAPI.TOKEN === 'function' ? await OpenAPI.TOKEN(options) : OpenAPI.TOKEN;
  const headers = new Headers(typeof OpenAPI.HEADERS === 'function' ? await OpenAPI.HEADERS(options) : OpenAPI.HEADERS);
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if ('current' in source && !source.current()) return;
  const response = await fetch(url.href, {
    credentials: OpenAPI.WITH_CREDENTIALS ? OpenAPI.CREDENTIALS : 'same-origin',
    redirect: 'current' in source ? 'error' : 'follow',
    headers,
  });
  if (!response.ok) throw new Error(`Не удалось скачать файл (${response.status})`);
  const blob = await response.blob();
  const filename = 'filename' in source ? source.filename : await invitationFilename(response, blob);
  if ('current' in source && !source.current()) return;
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}
