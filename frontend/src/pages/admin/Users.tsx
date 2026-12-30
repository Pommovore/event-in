import { useEffect, useState } from 'react';
import { api } from '../../api/client';
import type { AdminUser } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { formatRoleLabel } from '../../i18n';
import { Badge, ErrorBox, errorMessage, SuccessBox } from '../../ui';

export default function AdminUsers() {
  const { user } = useAuth();
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function load() {
    try {
      const data = await api.get<{ users: AdminUser[] }>('/admin/users');
      setUsers(data.users);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function patch(target: AdminUser, body: Record<string, unknown>) {
    setError(null);
    setNotice(null);
    try {
      await api.patch(`/admin/users/${target.id}`, body);
      setNotice('Utilisateur mis à jour.');
      await load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const isSuper = user?.global_role === 'super-admin';

  return (
    <>
      <h1 className="ei-section-title">Utilisateurs</h1>
      <ErrorBox message={error} />
      <SuccessBox message={notice} />
      <div className="ei-card">
        <div className="ei-table-wrap">
          <table className="ei-table">
            <thead>
              <tr>
                <th>Email</th>
                <th>Nom affiché</th>
                <th>Rôle</th>
                <th>Actif</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {users.map((target) => (
                <UserRow key={target.id} target={target} isSuper={isSuper} onPatch={patch} />
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

function UserRow({
  target,
  isSuper,
  onPatch,
}: {
  target: AdminUser;
  isSuper: boolean;
  onPatch: (target: AdminUser, body: Record<string, unknown>) => Promise<void>;
}) {
  const [displayName, setDisplayName] = useState(target.display_name ?? '');
  const [role, setRole] = useState(target.global_role);
  const [active, setActive] = useState(target.is_active);
  const canEditRole = isSuper;

  return (
    <tr>
      <td>{target.email ?? '—'}</td>
      <td>
        <input className="ei-input" style={{ maxWidth: 180 }} value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
      </td>
      <td>
        {canEditRole ? (
          <select className="ei-input" style={{ maxWidth: 140 }} value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="user">{formatRoleLabel('user')}</option>
            <option value="admin">{formatRoleLabel('admin')}</option>
            <option value="super-admin">{formatRoleLabel('super-admin')}</option>
          </select>
        ) : (
          <Badge tone="ei-badge-muted">{formatRoleLabel(target.global_role)}</Badge>
        )}
      </td>
      <td>
        <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
      </td>
      <td style={{ textAlign: 'right' }}>
        <button
          className="ei-btn-primary"
          onClick={() => void onPatch(target, { display_name: displayName, is_active: active, ...(canEditRole ? { global_role: role } : {}) })}
        >
          Enregistrer
        </button>
      </td>
    </tr>
  );
}
