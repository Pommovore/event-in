import { useEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { ErrorBox, errorMessage } from '../ui';

export default function VerifyPage() {
  const [params] = useSearchParams();
  const { verify } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return; // StrictMode : ne consommer le jeton qu'une fois
    started.current = true;
    const token = params.get('token');
    if (!token) {
      setError('Lien incomplet : jeton absent.');
      return;
    }
    verify(token)
      .then(() => navigate('/', { replace: true }))
      .catch((e) => setError(errorMessage(e)));
  }, [params, verify, navigate]);

  return (
    <div className="ei-card" style={{ maxWidth: 480, margin: '2rem auto' }}>
      <h2 style={{ marginTop: 0 }}>Vérification du lien…</h2>
      {error ? <ErrorBox message={error} /> : <p className="ei-muted">Connexion en cours.</p>}
    </div>
  );
}
