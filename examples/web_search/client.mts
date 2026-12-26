import { loadSakust, type SakustLibrary } from './build/search.mjs';

export interface SearchResults {
  lines: number;
  count: number;
  hits: [line: number, message: string][];
}

export async function openSearch() {
  const api: SakustLibrary = await loadSakust();
  return (data: Uint8Array, query: string, limit = 10n): SearchResults => {
    const text = api.search(data, query, limit);
    return JSON.parse(text);
  };
}
