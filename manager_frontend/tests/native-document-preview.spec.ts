import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { OpenAPI, type ManagedDocumentItem } from '../src/client';
import { openNativeDocumentPreview, openTn2Print } from '../src/features/documents/integrations/native-document-preview';

const previousOpenApi = {
  BASE: OpenAPI.BASE,
  TOKEN: OpenAPI.TOKEN,
  WITH_CREDENTIALS: OpenAPI.WITH_CREDENTIALS,
  CREDENTIALS: OpenAPI.CREDENTIALS,
};
const previousCreateObjectUrl = URL.createObjectURL;
const previousRevokeObjectUrl = URL.revokeObjectURL;

beforeEach(() => {
  OpenAPI.BASE = '/backend';
  OpenAPI.TOKEN = undefined;
  OpenAPI.WITH_CREDENTIALS = true;
  OpenAPI.CREDENTIALS = 'include';
});

afterEach(() => {
  OpenAPI.BASE = previousOpenApi.BASE;
  OpenAPI.TOKEN = previousOpenApi.TOKEN;
  OpenAPI.WITH_CREDENTIALS = previousOpenApi.WITH_CREDENTIALS;
  OpenAPI.CREDENTIALS = previousOpenApi.CREDENTIALS;
  vi.restoreAllMocks();
  vi.useRealTimers();
  if (previousCreateObjectUrl) URL.createObjectURL = previousCreateObjectUrl;
  else delete (URL as Partial<typeof URL>).createObjectURL;
  if (previousRevokeObjectUrl) URL.revokeObjectURL = previousRevokeObjectUrl;
  else delete (URL as Partial<typeof URL>).revokeObjectURL;
});

describe('openNativeDocumentPreview', () => {
  it('opens the draft PDF inline and releases its object URL', async () => {
    vi.useFakeTimers();
    const replace = vi.fn();
    vi.spyOn(window, 'open').mockReturnValue({ opener: null, location: { replace }, close: vi.fn() } as never);
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(
      new Blob(['draft pdf'], { type: 'application/pdf' }),
      { status: 200, headers: { 'Content-Type': 'application/pdf' } },
    ));
    URL.createObjectURL = vi.fn().mockReturnValue('blob:crm-draft-preview');
    URL.revokeObjectURL = vi.fn();

    await openNativeDocumentPreview(77);

    expect(fetch).toHaveBeenCalledWith(
      '/backend/api/manager/document-system/documents/77/preview',
      expect.objectContaining({ credentials: 'include' }),
    );
    expect(replace).toHaveBeenCalledWith('blob:crm-draft-preview');
    vi.advanceTimersByTime(60_000);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:crm-draft-preview');
  });

  it('closes the placeholder tab and exposes the backend error', async () => {
    const close = vi.fn();
    vi.spyOn(window, 'open').mockReturnValue({ opener: null, location: { replace: vi.fn() }, close } as never);
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(
      JSON.stringify({ detail: { message: 'У черновика нет активного шаблона' } }),
      { status: 409, headers: { 'Content-Type': 'application/json' } },
    ));

    await expect(openNativeDocumentPreview(77)).rejects.toThrow('У черновика нет активного шаблона');
    expect(close).toHaveBeenCalledOnce();
  });
});

it('prints the original issued TN-2 without regenerating it or selecting a signed copy', async () => {
  const close = vi.fn();
  vi.spyOn(window, 'open').mockReturnValue({ opener: null, location: { replace: vi.fn() }, close } as never);
  const fetch = vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
    new Response('frozen PDF', { headers: { 'Content-Type': 'application/pdf' } }));
  URL.createObjectURL = vi.fn().mockReturnValue('blob:tn2');
  URL.revokeObjectURL = vi.fn();
  OpenAPI.TOKEN = 'mock';
  const original = { id: 8, status: 'issued', artifacts: [{ kind: 'signed_pdf', id: 'signed' }, { kind: 'pdf', id: 'issued' }] } as ManagedDocumentItem;
  const offset = { x: 0, y: 0 };
  await openTn2Print(original, offset, false);
  await openTn2Print(original, offset, false);
  expect(fetch.mock.calls.map(([url]) => url)).toEqual(Array(2).fill('/backend/api/manager/document-system/artifacts/issued/download'));
  expect(fetch.mock.calls[0]?.[1]?.headers).toEqual({ Authorization: 'Bearer mock' });
  await expect(openTn2Print({ ...original, artifacts: [] }, offset, false)).rejects.toThrow('Нет выпущенного PDF');
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(close).toHaveBeenCalledOnce();
  await openTn2Print({ ...original, status: 'draft', artifacts: [] }, offset, false);
  expect(fetch.mock.calls.at(-1)?.[0]).toBe('/backend/api/manager/document-system/documents/8/preview');
});
