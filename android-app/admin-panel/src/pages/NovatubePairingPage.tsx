import { Navigate } from 'react-router-dom';
import { AppLayout } from '@/components/AppLayout';
import { PairingForm } from '@/components/NovatubePairing';
import { getCurrentUser } from '@/lib/api';
import { useT } from '@/lib/i18n';

export function NovatubePairingPage({ onLogout }: { onLogout: () => void }) {
  const t = useT();
  if (getCurrentUser()?.role !== 'super_admin') return <Navigate to="/activate" replace />;

  return (
    <AppLayout title={t('nav.novatubeCode')} onLogout={onLogout}>
      <div id="nova-quick-pair" className="mx-auto w-full max-w-md">
        <PairingForm onLogout={onLogout} />
      </div>
    </AppLayout>
  );
}
