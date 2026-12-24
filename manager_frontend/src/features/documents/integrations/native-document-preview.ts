import { calibratedTn2, type PrinterOffset } from '../model/tn2-print';
import { OpenAPI, type ManagedDocumentItem } from '../../../client';
import type { ApiRequestOptions } from '../../../client/core/ApiRequestOptions';

const resolveToken = async (method: ApiRequestOptions['method'], url: string) => {
  if (typeof OpenAPI.TOKEN === 'function') return OpenAPI.TOKEN({ method, url });
  return OpenAPI.TOKEN;
};

const fetchDocumentFile = async (path: string, query = '') => {
  const token = await resolveToken('GET', path);
  const response = await fetch(`${OpenAPI.BASE}${path}${query}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    credentials: OpenAPI.WITH_CREDENTIALS ? OpenAPI.CREDENTIALS : 'same-origin',
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    const detail = payload?.detail?.message || payload?.detail;
    throw new Error(typeof detail === 'string' ? detail : `Ошибка запроса (${response.status})`);
  }
  return response;
};

const fetchPreview = (documentId: number, query = '') =>
  fetchDocumentFile(`/api/manager/document-system/documents/${encodeURIComponent(String(documentId))}/preview`, query);

export const fetchDraftPreviewWithPage = async (documentId: number) => {
  const response = await fetchPreview(documentId, '?include_first_page=true');
  if (response.headers.get('Content-Type')?.startsWith('multipart/form-data')) {
    const files = await response.formData();
    const pdf = files.get('pdf');
    const firstPage = files.get('first_page');
    if (pdf instanceof Blob && pdf.type === 'application/pdf') {
      return { pdf, firstPage: firstPage instanceof Blob && firstPage.type === 'image/png' ? firstPage : null };
    }
    throw new Error('В предпросмотре отсутствует файл PDF.');
  }
  return { pdf: await response.blob(), firstPage: null };
};

const openPdf = async (load: () => Promise<Blob>) => {
  const popup = window.open('about:blank', '_blank');
  if (popup) popup.opener = null;
  try {
    const objectUrl = URL.createObjectURL(await load());
    if (popup) popup.location.replace(objectUrl);
    else window.location.assign(objectUrl);
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
  } catch (error) {
    popup?.close();
    throw error;
  }
};

export const openNativeDocumentPreview = (documentId: number) =>
  openPdf(async () => (await fetchPreview(documentId)).blob());

export const openTn2Print = (document: ManagedDocumentItem, offset: PrinterOffset, test: boolean) =>
  openPdf(async () => {
    const artifact = document.artifacts?.find(item => item.kind === 'pdf');
    if (document.status !== 'draft' && !artifact) throw new Error('Нет выпущенного PDF для печати.');
    const response = document.status === 'draft'
      ? await fetchPreview(document.id)
      : await fetchDocumentFile(`/api/manager/document-system/artifacts/${encodeURIComponent(artifact!.id)}/download`);
    return calibratedTn2(await response.blob(), offset, test);
  });

export const downloadNativeDraftDocx = async (documentId: number) => {
  const response = await fetchPreview(documentId, '?format=docx');
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = `КП-${documentId}.docx`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
};
