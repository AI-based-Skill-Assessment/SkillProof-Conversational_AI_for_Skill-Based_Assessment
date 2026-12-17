import { useEffect, useRef, useState } from 'react';
import QRCode from 'qrcode';
import { useTheme } from '../../core/theme';
import '../../styles/common/primitives.css';

/**
 * QRDisplay — renders a high-quality secure QR code linked to a verification URL.
 * Automatically adapts QR code colors and background to Light/Dark themes.
 */
export default function QRDisplay({ value, label, className = '', darkColor, lightColor }) {
  const canvasRef = useRef(null);
  const [error, setError] = useState(null);
  const { isDark } = useTheme();

  useEffect(() => {
    if (!value || !canvasRef.current) return;

    const qrDark = darkColor || (isDark ? '#ffffff' : '#000000');
    const qrLight = lightColor || (isDark ? '#1e2840' : '#ffffff');

    QRCode.toCanvas(
      canvasRef.current,
      value,
      {
        width: 190,
        margin: 2,
        color: {
          dark: qrDark,
          light: qrLight
        }
      },
      (err) => {
        if (err) {
          console.error('Failed to generate QR Code:', err);
          setError('Failed to generate QR code.');
        } else {
          setError(null);
        }
      }
    );
  }, [value, isDark, darkColor, lightColor]);

  return (
    // Plain: just the code and its ID, no box of its own (it sits inside a card already)
    <div className={`qr-display-card ${className}`} style={{
      background: 'transparent',
      border: 'none',
      borderRadius: 0,
      padding: 0,
      display: 'flex',
      flexDirection: 'column',
      alignItems: 'center',
      justifyContent: 'center',
      textAlign: 'center',
      boxShadow: 'none'
    }}>
      {error ? (
        <div style={{ color: 'var(--error)', fontSize: 13, textAlign: 'center' }}>{error}</div>
      ) : (
        <canvas ref={canvasRef} style={{ borderRadius: 'var(--radius-md)', display: 'block', maxWidth: '100%', height: 'auto' }} />
      )}
      {label && (
        <span style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)', marginTop: 10, letterSpacing: '0.02em' }}>
          {label}
        </span>
      )}
      <span style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
        Scan to verify
      </span>
    </div>
  );
}
