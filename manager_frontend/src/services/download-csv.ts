// Response.text() removes a UTF-8 BOM. Locally produced CSV may already include one.
export function downloadCsv(text: string, filename: string) {
  const blob = new Blob(['\uFEFF', text.replace(/^\uFEFF+/, '')], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
  } finally {
    URL.revokeObjectURL(url);
  }
}
