import { afterEach, describe, expect, it, vi } from 'vitest';
import { downloadCsv } from '../src/services/download-csv';
import { downloadSearchDemandCsv } from '../src/services/search-demand-export';

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Excel CSV download', () => {
  it.each(['server', 'local'])('saves one UTF-8 BOM, semicolons and CRLF for %s data', async source => {
    const createObjectURL = vi.fn().mockReturnValue('blob:download');
    const revokeObjectURL = vi.fn();
    vi.stubGlobal('URL', { createObjectURL, revokeObjectURL });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    if (source === 'server') downloadCsv('Платёж;Сумма\r\n123;10,05\r\n', 'bank-operations.csv');
    else downloadSearchDemandCsv([
      { provider: 'yandex_webmaster', query: 'монтаж', clicks: 1, impressions: 2, ctr: 50, avg_position: 3 },
    ], 'yandex');
    const blob = createObjectURL.mock.calls[0]![0] as Blob;
    const bytes = await new Promise<ArrayBuffer>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as ArrayBuffer);
      reader.onerror = reject;
      reader.readAsArrayBuffer(blob);
    });
    const text = new TextDecoder('utf-8', { ignoreBOM: true }).decode(bytes);
    expect(text).toMatch(/^\uFEFF[^\uFEFF]/);
    expect(text).toContain(';');
    expect(text).toContain('\r\n');
    expect(text).toContain(source === 'server' ? 'Платёж' : 'монтаж');
    expect(click).toHaveBeenCalledOnce();
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:download');
  });
});
