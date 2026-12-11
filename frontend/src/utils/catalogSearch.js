/**
 * Search the skills / roles catalogue as the candidate types.
 *
 * "p" matches anything whose name starts with P (Python, PHP, PyTorch...),
 * then anything with a word starting with P ("Apache Spark" does not, but
 * "Penetration Testing" and "Power BI" do), then known short forms
 * ("dsa" -> Data Structures and Algorithms). Every match is returned.
 */

const WORD_SPLIT = /[\s\-/.()&]+/;

function rank(name, aliases, q) {
  const n = name.toLowerCase();
  if (n.startsWith(q)) return 0;
  if (n.split(WORD_SPLIT).some((w) => w && w.startsWith(q))) return 1;
  if ((aliases || []).some((a) => a.startsWith(q))) return 2;
  return -1;
}

/**
 * @param {Array<string|{name:string, aliases?:string[]}>} items
 * @param {string} query
 * @param {Set<string>} [exclude] names to leave out (already chosen)
 * @returns {Array} matching items, best first, then alphabetical
 */
export function searchCatalog(items, query, exclude) {
  const q = (query || '').trim().toLowerCase();
  const scored = [];
  for (const item of items) {
    const name = typeof item === 'string' ? item : item.name;
    if (exclude && exclude.has(name)) continue;
    const r = q ? rank(name, typeof item === 'string' ? [] : item.aliases, q) : 0;
    if (r >= 0) scored.push([r, name.toLowerCase(), item]);
  }
  scored.sort((a, b) => a[0] - b[0] || a[1].localeCompare(b[1]));
  return scored.map((s) => s[2]);
}

/** Exact (case-insensitive) match on a name or alias, else null. */
export function findExact(items, text) {
  const q = (text || '').trim().toLowerCase().replace(/\s+/g, ' ');
  if (!q) return null;
  for (const item of items) {
    const name = typeof item === 'string' ? item : item.name;
    if (name.toLowerCase() === q) return item;
    if (typeof item !== 'string' && (item.aliases || []).includes(q)) return item;
  }
  return null;
}
