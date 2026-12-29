import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App';
import { AuthProvider } from './auth/AuthContext';
import { applySkin, currentSkin } from './skins';
import './index.css';

// Le skin est appliqué avant le premier rendu pour éviter tout flash.
applySkin(currentSkin());

// `basename` dérivé de BASE_URL : `/` en dev/test/pré-prod, `/event-in` en prod.
const basename = import.meta.env.BASE_URL.replace(/\/+$/, '') || '/';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter basename={basename}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
);
