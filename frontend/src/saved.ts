// Small choices kept in this browser. One that blocks site data just forgets them.
export function saved(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function save(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* it's forgotten when the page closes */
  }
}
