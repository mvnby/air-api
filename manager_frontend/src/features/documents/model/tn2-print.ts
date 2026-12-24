import type { NativeTemplateVersionItem } from '../../../client';

export const isTn2PrintVersion = (version?: NativeTemplateVersionItem) => {
  const fields = version?.placeholder_schema?.fields;
  return Array.isArray(fields) && fields.includes('waybill.tn2_stock_v2');
};

export type PrinterOffset = { x: number; y: number };
export const validOffset = (value: unknown) =>
  typeof value === 'number' && Number.isFinite(value) && Math.abs(value) <= 5;

// Always start from the original A4 file. Its approved 5 mm body offset is already baked in.
export async function calibratedTn2(source: Blob, { x, y }: PrinterOffset, test: boolean): Promise<Blob> {
  if (!validOffset(x) || !validOffset(y)) throw new Error('Проверьте смещение принтера.');
  if (!test && x === 0 && y === 0) return source;
  const { PDFDocument } = await import('pdf-lib');
  const pdf = await PDFDocument.load(await source.arrayBuffer(), { updateMetadata: false });
  const mm = 72 / 25.4;
  for (const page of pdf.getPages()) {
    if (test) {
      // The strip between the UNP block and the shipment date is blank.
      const start = { x: 55 * mm, y: page.getHeight() - 42 * mm };
      page.drawLine({ start, end: { ...start, x: start.x + 100 * mm }, thickness: 0.5 });
      for (let i = 0; i <= 10; i++) {
        const tick = { x: start.x + i * 10 * mm, y: start.y };
        page.drawLine({ start: tick, end: { ...tick, y: tick.y + 2 * mm }, thickness: 0.5 });
      }
      page.drawText('TEST   100 mm', { x: 95 * mm, y: start.y - 5 * mm, size: 9 });
    }
    page.translateContent(x * mm, -y * mm);
  }
  return new Blob([new Uint8Array(await pdf.save())], { type: 'application/pdf' });
}
