export const parseContentDispositionFilename = (header: string | null): string | undefined => {
    if (!header) return undefined;

    const utf8Match = header.match(/filename\*=UTF-8''([^;]+)/i);
    if (utf8Match?.[1]) {
        try {
            return decodeURIComponent(utf8Match[1].trim());
        } catch {
            return utf8Match[1].trim();
        }
    }

    const asciiMatch = header.match(/filename="?([^";]+)"?/i);
    return asciiMatch?.[1]?.trim();
};
