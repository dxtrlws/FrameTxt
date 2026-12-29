// What opens quick search (QuickSearch.tsx), apart from it so any page can have a button for it.
const MAC = /Mac|iPhone|iPad/.test(navigator.userAgent);
export const OPEN_SEARCH_EVENT = "frametxt:search";
export const SEARCH_KEYS = MAC ? "⌘K" : "Ctrl K";
export const openSearch = () => window.dispatchEvent(new Event(OPEN_SEARCH_EVENT));
/** ⌘K, or Ctrl+K where there's no ⌘ (on a Mac Ctrl+K cuts the rest of the line in a field). */
export const isSearchKey = (e: KeyboardEvent) => (MAC ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k";
