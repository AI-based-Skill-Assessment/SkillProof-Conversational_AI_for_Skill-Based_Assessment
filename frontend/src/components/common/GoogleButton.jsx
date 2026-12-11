import { useEffect, useRef, useState } from 'react';
import { useToast } from './Toast';
import { useTheme } from '../../core/theme';
import '../../styles/common/google-button.css';

export default function GoogleButton({ onSuccess, label = "Sign in with Google" }) {
  const containerRef = useRef(null);
  const toast = useToast();
  const { isDark } = useTheme();
  const [useMock, setUseMock] = useState(false);

  const configuredClientId = import.meta.env.VITE_GOOGLE_CLIENT_ID || "";
  const GOOGLE_CLIENT_ID = configuredClientId.includes("your_google_client_id_here")
    ? ""
    : configuredClientId;

  const successCallbackRef = useRef(onSuccess);
  useEffect(() => {
    successCallbackRef.current = onSuccess;
  }, [onSuccess]);

  useEffect(() => {
    if (!GOOGLE_CLIENT_ID) {
      setUseMock(true);
      return;
    }

    let timer = null;
    let cancelled = false;

    const initGoogleSignIn = () => {
      if (cancelled) return;
      if (window.google && containerRef.current) {
        try {
          window.google.accounts.id.initialize({
            client_id: GOOGLE_CLIENT_ID,
            callback: (response) => {
              if (response.credential) {
                if (successCallbackRef.current) successCallbackRef.current(response.credential);
              } else {
                toast.error('Google Auth Failed', 'No credentials returned.');
              }
            },
            auto_select: false,
          });

          // Re-render cleanly when the theme changes; Google's dark button
          // ('filled_black') blends with the dark UI instead of a bright white box.
          containerRef.current.innerHTML = '';
          window.google.accounts.id.renderButton(containerRef.current, {
            theme: isDark ? 'filled_black' : 'outline',
            size: 'large',
            text: 'signin_with',
            shape: 'rectangular',
          });
        } catch (err) {
          console.error("Failed to initialize Google Sign In:", err);
          setUseMock(true);
        }
      } else {
        timer = setTimeout(initGoogleSignIn, 400);
      }
    };

    initGoogleSignIn();

    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [GOOGLE_CLIENT_ID, toast, isDark]);

  const handleMockClick = () => {
    const email = prompt("Enter mock Gmail address for testing:", "candidate@gmail.com");
    if (!email) return;
    const name = prompt("Enter full name for mock registration:", "Aravind G");
    if (!name) return;
    
    const formattedName = name.trim().replace(/\s+/g, '-');
    const mockToken = `mock_google_${Date.now()}_${email.trim()}_${formattedName}`;
    onSuccess(mockToken);
  };

  if (useMock) {
    return (
      <button 
        type="button" 
        onClick={handleMockClick} 
        className="google-btn google-btn--mock"
        aria-label="Mock Google Sign In"
      >
        <svg className="google-btn__icon" viewBox="0 0 24 24" width="18" height="18" xmlns="http://www.w3.org/2000/svg">
          <path d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" fill="#4285F4"/>
          <path d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" fill="#34A853"/>
          <path d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z" fill="#FBBC05"/>
          <path d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z" fill="#EA4335"/>
        </svg>
        <span>{label} (Developer Preview)</span>
      </button>
    );
  }

  return (
    <div className="google-btn-container">
      <div ref={containerRef} id="google-signin-btn"></div>
    </div>
  );
}
