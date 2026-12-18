import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

const GAP = 8;
const WIDTH = 340;

/**
 * Small "i" icon that shows extra details on hover, keyboard focus or tap.
 * Keeps long explanations out of the layout until someone asks for them.
 * The box is drawn in a portal on <body> with fixed positioning, so later
 * cards on the page can never paint over it.
 */
export default function InfoTip({ label = 'Details', children }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const btnRef = useRef(null);
  const tipRef = useRef(null);
  const id = useId();

  function place() {
    const btn = btnRef.current;
    if (!btn) return;
    const r = btn.getBoundingClientRect();
    const width = Math.min(WIDTH, window.innerWidth - 16);
    const left = Math.max(8, Math.min(r.left, window.innerWidth - width - 8));
    const tipH = tipRef.current?.offsetHeight || 0;
    // Below the icon, or above it when there is no room underneath
    const below = r.bottom + GAP;
    const top = tipH && below + tipH > window.innerHeight - 8 ? Math.max(8, r.top - GAP - tipH) : below;
    setPos({ top, left, width });
  }

  useLayoutEffect(() => {
    if (open) place();
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    window.addEventListener('scroll', place, true);
    window.addEventListener('resize', place);
    return () => {
      window.removeEventListener('scroll', place, true);
      window.removeEventListener('resize', place);
    };
  }, [open]);

  return (
    <span
      style={{ display: 'inline-flex' }}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        ref={btnRef}
        type="button"
        aria-label={label}
        aria-describedby={open ? id : undefined}
        aria-expanded={open}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onClick={() => setOpen(v => !v)}
        onKeyDown={(e) => { if (e.key === 'Escape') setOpen(false); }}
        style={{
          width: 18,
          height: 18,
          borderRadius: '50%',
          border: '1px solid var(--border)',
          background: 'var(--surface-hover)',
          color: 'var(--text-secondary)',
          fontSize: 11,
          fontWeight: 700,
          fontStyle: 'italic',
          fontFamily: 'Georgia, serif',
          lineHeight: 1,
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          cursor: 'help',
          padding: 0,
        }}
      >
        i
      </button>
      {open && createPortal(
        <span
          ref={tipRef}
          id={id}
          role="tooltip"
          style={{
            position: 'fixed',
            top: pos?.top ?? -9999,
            left: pos?.left ?? -9999,
            width: pos?.width ?? WIDTH,
            zIndex: 10000,
            padding: '12px 14px',
            background: 'var(--surface-elevated)',
            border: '1px solid var(--border)',
            borderRadius: 'var(--radius-md)',
            boxShadow: 'var(--shadow-lg)',
            fontSize: 13,
            fontWeight: 400,
            lineHeight: 1.5,
            color: 'var(--text-primary)',
            textAlign: 'left',
            whiteSpace: 'normal',
            pointerEvents: 'none',
          }}
        >
          {children}
        </span>,
        document.body,
      )}
    </span>
  );
}
