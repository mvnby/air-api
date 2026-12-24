// @vitest-environment node
import { expect, it } from 'vitest';
import { decodePDFRawStream, PDFArray, PDFDocument, PDFRawStream } from 'pdf-lib';
import { calibratedTn2 } from '../src/features/documents/model/tn2-print';

it('translates every page of a fresh print copy once, preserving the original and omitting the test ruler', async () => {
  const mm = 72 / 25.4;
  const pdf = await PDFDocument.create();
  for (let i = 0; i < 2; i++) pdf.addPage([210 * mm, 297 * mm]).drawText('A4');
  const source = new Blob([await pdf.save()], { type: 'application/pdf' });
  expect(await calibratedTn2(source, { x: 0, y: 0 }, false)).toBe(source);
  for (const test of [true, false, false]) {
    const copy = await calibratedTn2(source, { x: 1, y: 2 }, test);
    const pages = (await PDFDocument.load(await copy.arrayBuffer())).getPages();
    expect(pages).toHaveLength(2);
    for (const page of pages) {
      expect(page.getWidth()).toBeCloseTo(210 * mm, 5);
      const streams = page.node.Contents() as PDFArray;
      const commands = streams.asArray().map((_, index) =>
        new TextDecoder().decode(decodePDFRawStream(streams.lookup(index, PDFRawStream)).decode())).join('\n');
      expect(commands.match(/1 0 0 1 2\.8346\d+ -5\.6692\d+ cm/g)).toHaveLength(1);
      expect(commands.includes('54455354')).toBe(test); // "TEST"
      const ruler = commands.match(/([\d.]+) ([\d.]+) m\s+([\d.]+) ([\d.]+) l/);
      if (test) {
        expect((Number(ruler?.[3]) - Number(ruler?.[1])) / mm).toBeCloseTo(100, 4);
        expect(ruler?.[2]).toBe(ruler?.[4]);
      } else expect(ruler).toBeNull();
    }
  }
});
