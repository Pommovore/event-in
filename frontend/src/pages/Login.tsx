import { useState } from 'react';
import type { FormEvent } from 'react';
import { Mail } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import { ErrorBox, SuccessBox, errorMessage } from '../ui';

export default function LoginPage() {
  const { requestLink } = useAuth();
  const [identifier, setIdentifier] = useState('');
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      setMessage(await requestLink(identifier));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="ei-card" style={{ maxWidth: 480, margin: '2rem auto' }}>
      <h2 style={{ marginTop: 0 }}>Connexion</h2>
      <p className="ei-muted">
        Sans mot de passe : nous envoyons un lien de vérification par courriel (usage unique).
      </p>
      <form onSubmit={onSubmit}>
        <label className="ei-label" htmlFor="identifier">Adresse courriel</label>
        <input
          id="identifier"
          className="ei-input"
          type="email"
          required
          value={identifier}
          onChange={(e) => setIdentifier(e.target.value)}
          placeholder="vous@exemple.fr"
        />
        <div style={{ marginTop: '1rem' }}>
          <button className="ei-btn-primary" disabled={busy}>
            <Mail size={15} /> {busy ? 'Envoi…' : 'Recevoir le lien de connexion'}
          </button>
        </div>
      </form>
      <SuccessBox message={message} />
      <ErrorBox message={error} />
    </div>
  );
}
