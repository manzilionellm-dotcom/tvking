import { Navigate } from 'react-router-dom';
import { AppLayout } from '@/components/AppLayout';
import { getCurrentUser, customersApi } from '@/lib/api';
import { CmsBoard } from '@/components/CmsBoard';

export default function Cms8k({onLogout}:{onLogout:()=>void}) {
  if (getCurrentUser()?.role !== 'super_admin') return <Navigate to="/" replace/>;
  return <AppLayout title="CMS-8K" subtitle="Suivi des abonnements" onLogout={onLogout}>
    <CmsBoard lookup={async (q,signal)=>{
      if (getCurrentUser()?.role !== 'super_admin') throw new Error('Accès réservé');
      const {items}=await customersApi.list(q,{limit:12,offset:0},signal);
      return items.map(c=>({id:c.id,label:c.name||c.email||'Client Atlas',hint:c.phone?.slice(-4)||c.id.slice(-4)}));
    }}/>
  </AppLayout>;
}

