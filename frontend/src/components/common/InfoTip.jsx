import { useId, useState } from 'react';

/**
 * Small "i" icon that shows extra details on hover, keyboard focus or tap.
 * Keeps long explanations out of the layout until someone asks for them.
 */
export default function InfoTip({ label = 'Details', children, align = 'left' }) {
  const [open, setOpen] = useState(false);
  const id = useId();

  return (
    <span
      style={{ position: 'relative', display: 'inline-flex' }}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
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
      {open && (
        <span
          id={id}
          role="tooltip"
          style={{
            position: 'absolute',
            top: 'calc(100% + 8px)',
            [align === 'right' ? 'right' : 'left']: 0,
            zIndex: 30,
            width: 'min(340px, 80vw)',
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
          }}
        >
          {children}
        </span>
      )}
    </span>
  );
}
