import { AppLayout } from '@/components/AppLayout';
import { HomeCinemaSettings } from './HomeCinemaSettings';

export function TmdbSettingsPage({ onLogout }: { onLogout: () => void }) {
  return (
    <AppLayout title="TMDB API" subtitle="Fonds cinéma : import, aperçu, ordre et rotation" onLogout={onLogout}>
      <HomeCinemaSettings onLogout={onLogout} />
    </AppLayout>
  );
}
