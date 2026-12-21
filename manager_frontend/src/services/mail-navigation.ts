import type { MailFolder } from './mail-workspace-api';
import { currentManagerHistoryTarget, goToManagerHistoryTarget, navigateManager, type ManagerHistoryTarget } from './manager-navigation-history';

export type MailFilters = { q: string; status: string; orderId: string };
export type MailListLocation = MailFilters & { folder: MailFolder; page: number };
export type MailComposeSource = { kind: 'reply' | 'copy'; id: number; version: number; procedure?: string };
export const emptyMailFilters = (): MailFilters => ({ q: '', status: '', orderId: '' });

export function readMailLocation(href: string, orderId?: number) {
  const { pathname, searchParams } = new URL(href, window.location.origin);
  const compose = searchParams.get('compose') === '1';
  const suffix = orderId ? searchParams.get('mailFolder') : pathname.replace(/\/$/, '').split('/').pop();
  const folder: MailFolder = suffix === 'outbox' || suffix === 'drafts' || suffix === 'inbox' ? suffix : compose ? 'drafts' : 'inbox';
  const page = Number(searchParams.get('page'));
  // Incoming messages can have negative IDs. The older "message" links are still in circulation.
  const id = Number(searchParams.get('emailId') || searchParams.get('message'));
  return {
    folder, q: searchParams.get('q') || '', status: folder === 'inbox' ? '' : searchParams.get('status') || '',
    orderId: orderId ? String(orderId) : searchParams.get('orderId') || '', page: Number.isSafeInteger(page) && page > 0 ? page : 1,
    emailId: Number.isSafeInteger(id) && id !== 0 ? id : null, compose, customerId: orderId ? null : searchParams.get('customerId'),
  };
}

export function mailHref(list: MailListLocation, detail?: number | 'compose', search = window.location.search, orderId?: number) {
  const params = new URLSearchParams(search);
  for (const key of ['q', 'status', 'orderId', 'page', 'emailId', 'message', 'compose', 'customerId']) params.delete(key);
  if (list.q) params.set('q', list.q);
  if (list.status && list.folder !== 'inbox') params.set('status', list.status);
  if (list.orderId) params.set('orderId', list.orderId);
  if (list.page > 1) params.set('page', String(list.page));
  if (detail === 'compose') params.set('compose', '1');
  else if (detail !== undefined) params.set('emailId', String(detail));
  if (orderId) {
    params.delete('orderId');
    params.set('section', 'correspondence');
    params.set('mailFolder', list.folder);
    return `/manager/orders/${orderId}?${params}`;
  }
  return `/manager/mail/${list.folder}${params.size ? `?${params}` : ''}`;
}

export function openMailDetail(href: string, fromDetail: boolean, source?: MailComposeSource, focusId?: number) {
  let origin: ManagerHistoryTarget | undefined = window.history.state?.mailOrigin;
  if (!fromDetail) {
    origin = currentManagerHistoryTarget();
    window.history.replaceState({ ...window.history.state, mailListPosition: { top: window.scrollY, focusId } }, '');
  }
  return navigateManager(href, { mailOrigin: origin, mailComposeSource: source }, fromDetail);
}

export function returnToMailList(list: MailListLocation, fallback = mailHref(list)) {
  const origin: ManagerHistoryTarget | undefined = window.history.state?.mailOrigin;
  if (origin && goToManagerHistoryTarget(origin, origin.href)) return;
  return navigateManager(fallback, {}, true);
}
