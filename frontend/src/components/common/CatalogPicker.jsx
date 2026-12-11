import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { searchCatalog, findExact } from '../../utils/catalogSearch';
import '../../styles/common/input.css';
import '../../styles/common/primitives.css';
import '../../styles/common/catalog-picker.css';

/**
 * CatalogPicker — type-ahead that only accepts values from a fixed list.
 *
 * mode="single": value is a string ('' until a valid item is picked).
 * mode="multi":  value is an array of names, shown as removable chips.
 *
 * Typing filters the list (see utils/catalogSearch); Enter, Tab-free clicks or
 * an exact match pick an item. Anything not in the list is never accepted.
 *
 * @param {Array<string|{name, category?, aliases?}>} items
 */
export default function CatalogPicker({
  id: propId,
  label,
  required,
  helper,
  error,
  placeholder,
  items = [],
  mode = 'single',
  value,
  onChange,
  max = Infinity,
  disabled = false,
  loading = false,
  emptyText = 'No match. Please choose from the list.',
}) {
  const generatedId = useId();
  const id = propId || generatedId;
  const listId = `${id}-listbox`;
  const multi = mode === 'multi';
  const selected = multi ? value || [] : value ? [value] : [];

  const [query, setQuery] = useState(multi ? '' : value || '');
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [touched, setTouched] = useState(false);
  const wrapRef = useRef(null);
  const inputRef = useRef(null);
  const listRef = useRef(null);

  // Keep the single-mode text in step with a value set from outside
  useEffect(() => {
    if (!multi) setQuery(value || '');
  }, [value, multi]);

  const exclude = useMemo(() => new Set(multi ? selected : []), [multi, selected]);
  // In single mode, once something is picked, show the whole list again on focus
  const searchText = !multi && value && query === value ? '' : query;
  const results = useMemo(() => searchCatalog(items, searchText, exclude), [items, searchText, exclude]);
  const atMax = multi && selected.length >= max;

  useEffect(() => { setActive(0); }, [searchText]);

  useEffect(() => {
    function onDown(e) {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false);
    }
    document.addEventListener('mousedown', onDown);
    document.addEventListener('touchstart', onDown);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('touchstart', onDown);
    };
  }, []);

  // Keep the highlighted option visible while using the arrow keys
  useEffect(() => {
    const el = listRef.current?.querySelector(`[data-index="${active}"]`);
    el?.scrollIntoView({ block: 'nearest' });
  }, [active, open]);

  const nameOf = (item) => (typeof item === 'string' ? item : item.name);

  function pick(item) {
    const name = nameOf(item);
    if (multi) {
      if (!selected.includes(name) && !atMax) onChange([...selected, name]);
      setQuery('');
      inputRef.current?.focus();
    } else {
      onChange(name);
      setQuery(name);
      setOpen(false);
    }
    setTouched(false);
  }

  function remove(name) {
    onChange(selected.filter((s) => s !== name));
    inputRef.current?.focus();
  }

  function onInput(e) {
    const text = e.target.value;
    setQuery(text);
    setOpen(true);
    // Editing the text un-picks the role until a valid one is chosen again
    if (!multi && value && text !== value) onChange('');
  }

  function onKeyDown(e) {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setOpen(true);
      setActive((i) => Math.min(i + 1, Math.max(results.length - 1, 0)));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (e.key === 'Enter' || (multi && e.key === ',')) {
      if (!open && e.key === 'Enter') return; // list closed: let Enter submit the form
      e.preventDefault();
      // Prefer an exact typed match ("sql" -> SQL, not SQLite), else the highlighted option
      const exact = query.trim() ? findExact(items, query) : null;
      const choice = exact && !exclude.has(nameOf(exact)) ? exact : results[active];
      if (choice) pick(choice);
    } else if (e.key === 'Escape') {
      setOpen(false);
    } else if (multi && e.key === 'Backspace' && !query && selected.length) {
      remove(selected[selected.length - 1]);
    }
  }

  function onBlur() {
    // Accept an exact typed match (e.g. "python" -> Python); otherwise flag it
    const text = query.trim();
    if (!text) return;
    const exact = findExact(items, text);
    if (exact && !exclude.has(nameOf(exact))) {
      if (multi || !value) pick(exact);
      return;
    }
    if (!multi && value && text === value) return;
    setTouched(true);
  }

  const invalidText = touched && query.trim()
    ? `"${query.trim()}" is not in the list. Please choose one of the suggestions.`
    : null;
  const shownError = error || invalidText;

  return (
    <div className="common-input-wrapper catalog-picker" ref={wrapRef}>
      {label && (
        <label htmlFor={id} className={`common-input__label${required ? ' common-input__label--required' : ''}`}>
          {label}
        </label>
      )}

      <div className="catalog-picker__anchor">
      <div
        className={`catalog-picker__field${open ? ' is-open' : ''}${shownError ? ' is-error' : ''}${disabled ? ' is-disabled' : ''}`}
        onClick={() => { if (!disabled) { inputRef.current?.focus(); setOpen(true); } }}
      >
        {multi && selected.map((name) => (
          <span key={name} className="catalog-picker__chip">
            {name}
            <button
              type="button"
              className="catalog-picker__chip-remove"
              aria-label={`Remove ${name}`}
              onClick={(e) => { e.stopPropagation(); remove(name); }}
            >
              ×
            </button>
          </span>
        ))}
        <input
          ref={inputRef}
          id={id}
          className="catalog-picker__input"
          type="text"
          role="combobox"
          aria-expanded={open}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-invalid={Boolean(shownError)}
          aria-activedescendant={open && results[active] ? `${id}-opt-${active}` : undefined}
          autoComplete="off"
          spellCheck={false}
          value={query}
          placeholder={atMax ? `Maximum ${max} reached` : (multi && selected.length ? 'Add another…' : placeholder)}
          disabled={disabled || atMax}
          onChange={onInput}
          onFocus={() => setOpen(true)}
          onKeyDown={onKeyDown}
          onBlur={onBlur}
        />
        <span className="catalog-picker__chevron" aria-hidden="true">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M6 9l6 6 6-6" />
          </svg>
        </span>
      </div>

      {open && !disabled && !atMax && (
        <div className="common-select__dropdown catalog-picker__dropdown" role="presentation">
          <div className="catalog-picker__summary" aria-live="polite">
            {loading
              ? 'Loading list…'
              : results.length
                ? `${results.length} ${results.length === 1 ? 'match' : 'matches'}${searchText.trim() ? ` for "${searchText.trim()}"` : ''}`
                : emptyText}
          </div>
          <ul className="common-select__options catalog-picker__options" role="listbox" id={listId} ref={listRef}>
            {results.map((item, i) => {
              const name = nameOf(item);
              const q = searchText.trim();
              const prefix = q && name.toLowerCase().startsWith(q.toLowerCase()) ? name.slice(0, q.length) : '';
              return (
                <li
                  key={name}
                  id={`${id}-opt-${i}`}
                  data-index={i}
                  role="option"
                  aria-selected={i === active}
                  className={`common-select__option${i === active ? ' catalog-picker__option--active' : ''}${!multi && name === value ? ' common-select__option--selected' : ''}`}
                  onMouseDown={(e) => e.preventDefault()}
                  onMouseEnter={() => setActive(i)}
                  onClick={() => pick(item)}
                >
                  <span className="common-select__option-label">
                    {prefix ? <><strong>{prefix}</strong>{name.slice(prefix.length)}</> : name}
                  </span>
                  {typeof item !== 'string' && item.category && (
                    <span className="catalog-picker__category">{item.category}</span>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      </div>

      {shownError && (
        <span className="common-input__error" role="alert">{shownError}</span>
      )}
      {!shownError && helper && <span className="common-input__helper">{helper}</span>}
    </div>
  );
}
