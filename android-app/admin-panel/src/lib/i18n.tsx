import {
  createContext, useCallback, useContext, useEffect, useState, type ReactNode,
} from 'react';

// =========================================================
//  i18n.tsx — Multilangue du panel (FR / EN / AR)
// =========================================================
//  Leger, sans dependance. La langue est memorisee en localStorage
//  (par appareil/navigateur). L'arabe bascule l'interface en
//  droite-a-gauche (dir=rtl) automatiquement.
// =========================================================

export type Lang = 'fr' | 'en' | 'ar';

export const LANGS: { code: Lang; label: string }[] = [
  { code: 'fr', label: 'Français' },
  { code: 'en', label: 'English' },
  { code: 'ar', label: 'العربية' },
];

const RTL: Lang[] = ['ar'];
const STORE_KEY = 'panel_lang';

// Dictionnaire : cle -> { fr, en, ar }
const STR: Record<string, Record<Lang, string>> = {
  // --- Marque / roles ---
  'brand': { fr: 'The Few', en: 'The Few', ar: 'The Few' },
  'role.admin': { fr: 'Super Admin', en: 'Super Admin', ar: 'المشرف العام' },
  'role.reseller': { fr: 'Revendeur', en: 'Reseller', ar: 'موزّع' },
  'role.adminFull': { fr: 'Administrateur', en: 'Administrator', ar: 'مدير' },

  // --- Navigation ---
  'nav.dashboard': { fr: 'Tableau de bord', en: 'Dashboard', ar: 'لوحة التحكم' },
  'nav.novatubeCode': { fr: 'NovaTube · Code à 6 chiffres', en: 'NovaTube · 6-digit code', ar: 'NovaTube · رمز من 6 أرقام' },
  'nav.activate': { fr: 'Activer une box', en: 'Activate a box', ar: 'تفعيل جهاز' },
  'nav.pushSource': { fr: 'Pousser une playlist', en: 'Push a playlist', ar: 'إرسال قائمة تشغيل' },
  'nav.controlCenter': { fr: 'Centre de contrôle', en: 'Control center', ar: 'مركز التحكم' },
  'nav.forceUpdate': { fr: 'Mise à jour forcée', en: 'Force update', ar: 'تحديث إجباري' },
  'nav.online': { fr: 'En ligne', en: 'Online', ar: 'متصل' },
  'nav.insights': { fr: 'Pilotage', en: 'Insights', ar: 'لوحة القيادة' },
  'nav.cms8k': { fr: 'CMS-8K', en: 'CMS-8K', ar: 'CMS-8K' },
  'nav.featured': { fr: 'Favori du jour', en: 'Daily pick', ar: 'مختار اليوم' },
  'nav.theme': { fr: 'Thème', en: 'Theme', ar: 'السمة' },
  'nav.ad': { fr: 'Pub vidéo', en: 'Video ad', ar: 'إعلان فيديو' },
  'nav.pricing': { fr: 'Tarifs', en: 'Pricing', ar: 'الأسعار' },
  'nav.reviews': { fr: 'Avis clients', en: 'Reviews', ar: 'آراء العملاء' },
  'nav.homeManager': { fr: 'Accueil', en: 'Home', ar: 'الرئيسية' },
  'nav.notifications': { fr: 'Annonces', en: 'Announcements', ar: 'الإعلانات' },
  'nav.panelAlerts': { fr: 'Alertes du panneau', en: 'Panel alerts', ar: 'تنبيهات اللوحة' },
  'nav.resellers': { fr: 'Revendeurs', en: 'Resellers', ar: 'الموزّعون' },
  'nav.myResellers': { fr: 'Mes revendeurs', en: 'My resellers', ar: 'موزّعوني' },
  'nav.customers': { fr: 'Clients', en: 'Customers', ar: 'العملاء' },
  'nav.devices': { fr: 'Appareils', en: 'Devices', ar: 'الأجهزة' },
  'nav.myDevices': { fr: 'Mes appareils', en: 'My devices', ar: 'أجهزتي' },
  'nav.blackbox': { fr: 'Boîte noire', en: 'Black box', ar: 'الصندوق الأسود' },
  'nav.apps': { fr: 'Applications', en: 'Apps', ar: 'التطبيقات' },
  'nav.servers': { fr: 'Serveurs', en: 'Servers', ar: 'الخوادم' },
  'nav.chaines': { fr: 'Listes', en: 'Lists', ar: 'القوائم' },
  'nav.activations': { fr: 'Historique des activations', en: 'Activation history', ar: 'سجل التفعيلات' },
  'nav.myActivations': { fr: 'Mes activations', en: 'My activations', ar: 'تفعيلاتي' },
  'nav.history': { fr: 'Historique', en: 'History', ar: 'السجل' },
  'limits.title': { fr: 'Limites', en: 'Limits', ar: 'الحدود' },
  'limits.activations': { fr: 'Licences actives maximum (vide : illimité, 0 : aucune)', en: 'Maximum active licenses (empty: unlimited, 0: none)', ar: 'الحد الأقصى للتراخيص النشطة' },
  'limits.expiry': { fr: 'Expiration du compte (heure locale)', en: 'Account expiry (local time)', ar: 'انتهاء الحساب (التوقيت المحلي)' },
  'limits.children': { fr: 'Sous-revendeurs maximum (0 par défaut)', en: 'Maximum sub-resellers (default 0)', ar: 'الحد الأقصى للموزعين الفرعيين (0 افتراضياً)' },
  'limits.plans': { fr: 'Plans et durées autorisés', en: 'Allowed plans and durations', ar: 'الخطط والمدد المسموحة' },
  'limits.note': { fr: 'Les plafonds sont contrôlés par le serveur. Les règles générales des plans revendeurs restent prioritaires.', en: 'Limits are enforced by the server. General reseller plan restrictions still apply.', ar: 'يتحقق الخادم من الحدود وتبقى قيود خطط الموزعين سارية.' },
  'limits.delete': { fr: 'Supprimer', en: 'Delete', ar: 'حذف' },
  'limits.status': { fr: 'Statut initial', en: 'Initial status', ar: 'الحالة الأولية' },
  'limits.active': { fr: 'Actif', en: 'Active', ar: 'نشط' },
  'limits.suspended': { fr: 'Suspendu', en: 'Suspended', ar: 'معلق' },
  'limits.deleteConfirm': { fr: 'Supprimer ce compte vide ? Les comptes avec historique ou clients doivent être suspendus :', en: 'Delete this empty account? Accounts with history or customers must be suspended:', ar: 'حذف الحساب الفارغ؟ يجب تعليق الحسابات ذات العملاء أو السجل:' },
  'security.title': { fr: 'Sécurité — Google Authenticator', en: 'Security — Google Authenticator', ar: 'الأمان — Google Authenticator' },
  'security.loginCode': { fr: 'Code 2FA ou secours (si activé)', en: '2FA or recovery code (if enabled)', ar: 'رمز التحقق أو الاسترداد (إن كان مفعلاً)' },
  'security.enabled': { fr: 'Double authentification activée', en: 'Two-factor authentication enabled', ar: 'المصادقة الثنائية مفعلة' },
  'security.disabled': { fr: 'Double authentification désactivée', en: 'Two-factor authentication disabled', ar: 'المصادقة الثنائية غير مفعلة' },
  'security.setup': { fr: 'Configurer Google Authenticator', en: 'Set up Google Authenticator', ar: 'إعداد Google Authenticator' },
  'security.manual': { fr: 'Clé de configuration manuelle', en: 'Manual setup key', ar: 'مفتاح الإعداد اليدوي' },
  'security.scan': { fr: 'Scanne ce QR dans Google Authenticator, puis confirme avec le code à 6 chiffres. Valable 10 minutes.', en: 'Scan this QR in Google Authenticator, then confirm the 6-digit code. Valid for 10 minutes.', ar: 'امسح الرمز ثم أدخل رمز التحقق. صالح لمدة 10 دقائق.' },
  'security.code': { fr: 'Code Google Authenticator ou secours', en: 'Google Authenticator or recovery code', ar: 'رمز Google Authenticator أو الاسترداد' },
  'security.confirm': { fr: 'Confirmer et activer', en: 'Confirm and enable', ar: 'تأكيد وتفعيل' },
  'security.disable': { fr: 'Désactiver la double authentification', en: 'Disable two-factor authentication', ar: 'تعطيل المصادقة الثنائية' },
  'security.recovery': { fr: 'Conserve ces codes de secours hors ligne. Affichés une seule fois, chaque code est utilisable une fois.', en: 'Store these recovery codes offline. Shown only once; each code can be used once.', ar: 'احفظ رموز الاسترداد دون اتصال. تظهر مرة واحدة وتستخدم مرة واحدة.' },
  'security.logoutAll': { fr: 'Déconnecter toutes mes sessions', en: 'Sign out all my sessions', ar: 'تسجيل الخروج من جميع الجلسات' },
  'security.logoutConfirm': { fr: 'Déconnecter tous tes appareils, y compris celui-ci ?', en: 'Sign out all devices, including this one?', ar: 'هل تريد تسجيل الخروج من جميع الأجهزة؟' },
  'security.unavailable': { fr: 'Sécurité indisponible, réessaie.', en: 'Security unavailable, please retry.', ar: 'الأمان غير متاح، حاول مجدداً.' },
  'control.live': { fr: 'Contrôle en direct', en: 'Live Control', ar: 'التحكم المباشر' },
  'control.analytics': { fr: 'Statistiques — En ligne', en: 'Analytics — Online', ar: 'الإحصاءات — المتصلون' },
  'references.usernames': { fr: 'Identifiant(s)', en: 'Username(s)', ar: 'أسماء المستخدمين' },
  'nav.references': { fr: 'Références', en: 'References', ar: 'المراجع' },
  'nav.transfer': { fr: 'Transférer', en: 'Transfer', ar: 'نقل' },
  'nav.families': { fr: 'Famille', en: 'Family', ar: 'العائلة' },
  'nav.account': { fr: 'Mon compte', en: 'My account', ar: 'حسابي' },

  // --- Sections du menu (regroupement Sidebar) ---
  'navsec.activation': { fr: 'Activation & abonnés', en: 'Activation & subscribers', ar: 'التفعيل والمشتركون' },
  'navsec.control':   { fr: 'Vue d’ensemble', en: 'Overview', ar: 'نظرة عامة' },
  'navsec.customers': { fr: 'Abonnés', en: 'Subscribers', ar: 'المشتركون' },
  'navsec.apps':      { fr: 'Versions de l’app', en: 'App versions', ar: 'إصدارات التطبيق' },
  'navsec.resellers': { fr: 'Réseau de vente', en: 'Sales network', ar: 'شبكة البيع' },
  'navsec.channels': { fr: 'Chaînes & sources', en: 'Channels & sources', ar: 'القنوات والمصادر' },
  'navsec.content': { fr: 'Contenu affiché', en: 'On-screen content', ar: 'المحتوى المعروض' },
  'navsec.system': { fr: 'Système', en: 'System', ar: 'النظام' },

  // --- Commun ---
  'common.credits': { fr: 'Crédits', en: 'Credits', ar: 'الأرصدة' },
  'common.logout': { fr: 'Se déconnecter', en: 'Sign out', ar: 'تسجيل الخروج' },
  'common.save': { fr: 'Enregistrer', en: 'Save', ar: 'حفظ' },
  'common.cancel': { fr: 'Annuler', en: 'Cancel', ar: 'إلغاء' },
  'common.close': { fr: 'Fermer', en: 'Close', ar: 'إغلاق' },
  'common.language': { fr: 'Langue', en: 'Language', ar: 'اللغة' },
  'a11y.skip': { fr: 'Aller au contenu', en: 'Skip to content', ar: 'تخطي إلى المحتوى' },
  'a11y.openMenu': { fr: 'Ouvrir le menu', en: 'Open menu', ar: 'فتح القائمة' },
  'a11y.closeMenu': { fr: 'Fermer le menu', en: 'Close menu', ar: 'إغلاق القائمة' },
  'a11y.nav': { fr: 'Navigation principale', en: 'Main navigation', ar: 'التنقل الرئيسي' },

  // --- Connexion ---
  'login.subtitleAdmin': { fr: 'Super Admin', en: 'Super Admin', ar: 'المشرف العام' },
  'login.subtitleReseller': { fr: 'Espace revendeur', en: 'Reseller area', ar: 'مساحة الموزّع' },
  'login.tabAdmin': { fr: 'Admin', en: 'Admin', ar: 'المشرف' },
  'login.tabReseller': { fr: 'Revendeur', en: 'Reseller', ar: 'موزّع' },
  'login.adminDesc': { fr: 'Propriétaire — accès total : revendeurs, apps, clients, serveurs.', en: 'Owner — full access: resellers, apps, customers, servers.', ar: 'المالك — وصول كامل: الموزّعون والتطبيقات والعملاء والخوادم.' },
  'login.resellerDesc': { fr: 'Revendeur — active tes clients avec tes crédits.', en: 'Reseller — activate your clients with your credits.', ar: 'الموزّع — فعّل عملاءك باستخدام رصيدك.' },
  'login.identifier': { fr: 'Identifiant', en: 'Username', ar: 'المعرّف' },
  'login.password': { fr: 'Mot de passe', en: 'Password', ar: 'كلمة المرور' },
  'login.signin': { fr: 'Se connecter', en: 'Sign in', ar: 'تسجيل الدخول' },
  'login.signing': { fr: 'Connexion…', en: 'Signing in…', ar: 'جارٍ الدخول…' },
  'login.fail': { fr: 'Connexion impossible. Réessaie.', en: 'Sign-in failed. Try again.', ar: 'تعذّر تسجيل الدخول. حاول مجددًا.' },
  'login.hintReseller': { fr: "Connecte-toi avec l'email et le mot de passe fournis par ton fournisseur.", en: 'Sign in with the email and password provided by your supplier.', ar: 'سجّل الدخول بالبريد وكلمة المرور المقدّمين من مزوّدك.' },

  // --- Dashboard ---
  'dash.subtitle': { fr: "Vue d'ensemble", en: 'Overview', ar: 'نظرة عامة' },
  'dash.clients': { fr: 'Clients', en: 'Clients', ar: 'العملاء' },
  'dash.devices': { fr: 'Appareils', en: 'Devices', ar: 'الأجهزة' },
  'dash.licenses': { fr: 'Licences', en: 'Licenses', ar: 'التراخيص' },
  'dash.active': { fr: 'Actives', en: 'Active', ar: 'نشِطة' },
  'dash.expired': { fr: 'Expirées', en: 'Expired', ar: 'منتهية' },
  'dash.apps': { fr: 'Apps gérées', en: 'Managed apps', ar: 'التطبيقات' },
  'dash.resellers': { fr: 'Revendeurs', en: 'Resellers', ar: 'الموزّعون' },
  'dash.revenue30': { fr: 'Revenu 30j', en: 'Revenue 30d', ar: 'إيراد 30 يوم' },
  'dash.myCredits': { fr: 'Mes crédits', en: 'My credits', ar: 'أرصدتي' },

  // --- Mon compte ---
  'account.identifier': { fr: 'Identifiant', en: 'Username', ar: 'المعرّف' },
  'account.role': { fr: 'Rôle', en: 'Role', ar: 'الدور' },
  'account.changePwd': { fr: 'Changer mon mot de passe', en: 'Change my password', ar: 'تغيير كلمة المرور' },
  'account.current': { fr: 'Mot de passe actuel', en: 'Current password', ar: 'كلمة المرور الحالية' },
  'account.new': { fr: 'Nouveau mot de passe', en: 'New password', ar: 'كلمة المرور الجديدة' },
  'account.confirm': { fr: 'Confirmer le nouveau', en: 'Confirm new', ar: 'تأكيد الجديدة' },
  'account.update': { fr: 'Mettre à jour', en: 'Update', ar: 'تحديث' },
  'account.updating': { fr: 'Modification…', en: 'Updating…', ar: 'جارٍ التحديث…' },
  'account.pwdOk': { fr: 'Mot de passe modifié ✔', en: 'Password changed ✔', ar: 'تم تغيير كلمة المرور ✔' },
  'account.pwdShort': { fr: 'Au moins 12 caractères : majuscule, minuscule et chiffre.', en: 'At least 12 characters: uppercase, lowercase and digit.', ar: '12 حرفًا على الأقل مع أحرف كبيرة وصغيرة ورقم.' },
  'account.pwdMismatch': { fr: 'La confirmation ne correspond pas.', en: 'Confirmation does not match.', ar: 'التأكيد غير مطابق.' },
};

function applyDir(lang: Lang) {
  if (typeof document === 'undefined') return;
  document.documentElement.dir = RTL.includes(lang) ? 'rtl' : 'ltr';
  document.documentElement.lang = lang;
}

export function getLang(): Lang {
  try {
    const v = localStorage.getItem(STORE_KEY) as Lang | null;
    if (v && LANGS.some((l) => l.code === v)) return v;
  } catch { /* ignore */ }
  return 'fr';
}

interface I18nCtx { lang: Lang; setLang: (l: Lang) => void; t: (k: string) => string; }
const Ctx = createContext<I18nCtx>({ lang: 'fr', setLang: () => {}, t: (k) => k });

export function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(getLang());

  useEffect(() => { applyDir(lang); }, [lang]);

  const setLang = useCallback((l: Lang) => {
    try { localStorage.setItem(STORE_KEY, l); } catch { /* ignore */ }
    setLangState(l);
  }, []);

  const t = useCallback(
    (k: string) => {
      const e = STR[k];
      if (!e) return k;
      return e[lang] || e.fr || k;
    },
    [lang],
  );

  return <Ctx.Provider value={{ lang, setLang, t }}>{children}</Ctx.Provider>;
}

export function useI18n(): I18nCtx { return useContext(Ctx); }
export function useT(): (k: string) => string { return useContext(Ctx).t; }

/// Petit selecteur de langue reutilisable (login, mon compte…).
export function LangSelect({ className }: { className?: string }) {
  const { lang, setLang, t } = useI18n();
  return (
    <select
      value={lang}
      onChange={(e) => setLang(e.target.value as Lang)}
      aria-label={t('common.language')}
      className={
        className ||
        'rounded-md border border-white/10 bg-slate px-2 py-1.5 text-xs text-ink-secondary outline-none focus:ring-1 focus:ring-accent'
      }
    >
      {LANGS.map((l) => (
        <option key={l.code} value={l.code}>{l.label}</option>
      ))}
    </select>
  );
}
