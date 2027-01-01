// VIRA TV : pages publiques (politique de confidentialité) et chaînes de démonstration
// pour l'examen Google Play. Aucun secret, aucune base de données, aucun cookie.
const MEDIA = 'https://raw.githubusercontent.com/manzilionellm-dotcom/tvking/96d2ab52e8688125364b1fe944f2ae0b845e953c/';
const LOOPS = { direct1: 150, direct2: 75, direct3: 75 }; // segments de 4 secondes

const css = `html{color-scheme:light dark}body{margin:0;background:#0b0a10;color:#efedf6;font:17px/1.65 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}main{max-width:760px;margin:auto;padding:36px 22px 72px}nav{display:flex;gap:20px;margin-bottom:28px}a{color:#c6a8ff;overflow-wrap:anywhere}h1{font-size:clamp(28px,5vw,40px);line-height:1.2;margin:0 0 10px}h2{font-size:22px;line-height:1.35;margin:34px 0 10px}p{margin:0 0 14px}li{margin-bottom:10px}small{color:#b4afc4}hr{border:0;border-top:1px solid #34303f;margin:52px 0}@media(prefers-color-scheme:light){body{background:#fff;color:#1b1824}a{color:#5b2bb5}small{color:#5d586b}hr{border-color:#d9d5e3}}`;

const fr = `<h1>Politique de confidentialité — VIRA TV</h1>
<p><small>Mise à jour le 1er janvier 2027</small></p>
<h2>1. VIRA TV et contact</h2>
<p>VIRA TV est un lecteur multimédia pour appareils Android, publié par 7 MOTION sur Google Play. Vous lisez vos propres listes M3U ou Xtream, sans créer de compte. VIRA TV ne fournit ni chaîne, ni film, ni abonnement.</p>
<p>Pour toute question sur vos données, écrivez à <a href="mailto:lionel930031@gmail.com">lionel930031@gmail.com</a>.</p>
<h2>2. Ce qui reste sur votre appareil</h2>
<p>Vos listes, vos identifiants de fournisseur, vos profils, vos favoris, le guide des programmes, vos réglages et votre historique de lecture sont conservés sur votre appareil.</p>
<p>Si vous enregistrez une émission, le fichier original reste dans l’espace de stockage de l’application. VIRA TV en crée ensuite une copie MP4 dans la galerie vidéo de l’appareil. Les applications que vous autorisez à lire vos vidéos peuvent voir cette copie.</p>
<h2>3. Vos sources</h2>
<p>Lors de l’import d’une liste, de son actualisation, du chargement d’images ou de la lecture, les serveurs de vos sources reçoivent votre adresse IP, les requêtes et, si nécessaire, vos identifiants de fournisseur. Un lien de lecture peut contenir un mot de passe. Avec une source HTTP, ces informations circulent en clair. Choisissez HTTPS quand votre fournisseur le propose.</p>
<h2>4. Données transmises à notre service</h2>
<p>VIRA TV communique automatiquement avec notre service api.zuno8k.com, hébergé par Cloudflare. Il reçoit :</p>
<ul>
<li><strong>L’identification de l’installation.</strong> Un identifiant et une clé propres à l’installation, et le code commençant par EM affiché dans l’application. Le service vérifie la clé à l’aide de son empreinte.</li>
<li><strong>L’appareil et la connexion.</strong> Le modèle, les versions d’Android et de l’application, les heures de connexion, l’adresse IP et le pays approximatif qui en est déduit.</li>
<li><strong>L’utilisation.</strong> La chaîne regardée et les identifiants de 50 chaînes récentes au maximum.</li>
<li><strong>L’inventaire de vos listes.</strong> Pour cinq listes au maximum : le type, le nom, le serveur, le nombre de chaînes et l’état actif. Le nom d’utilisateur Xtream peut figurer dans l’envoi ; le service le retire avant d’enregistrer l’inventaire. Le mot de passe n’en fait pas partie.</li>
<li><strong>Les listes attribuées à distance.</strong> Si vous faites associer votre appareil avec son code, le service enregistre l’adresse de la liste et ses identifiants pour les transmettre à l’application. Il conserve aussi la trace de ces attributions.</li>
<li><strong>Vos avis.</strong> Si vous envoyez un avis depuis l’application, sa note et son texte.</li>
</ul>
<p>Ces données servent à reconnaître votre installation, à synchroniser vos réglages et vos listes, à vous dépanner et à prévenir les abus. L’application ne propose pas de couper ces échanges, sauf le journal de diagnostic décrit ci-dessous.</p>
<h2>5. Vos choix dans l’application</h2>
<ul>
<li><strong>Journal de diagnostic.</strong> L’envoi du journal technique au support est activé par défaut. Il contient des événements de démarrage et de lecture, des erreurs et des informations sur les décodeurs. L’application masque les adresses de flux et les identifiants avant l’envoi. Le journal reste lié au code de votre installation. Vous pouvez couper cet envoi dans Réglages → En plus → Journal au support.</li>
<li><strong>Illustrations de films.</strong> Si vous activez les illustrations TMDB, notre service interroge The Movie Database avec le titre, l’année, la langue et le type de contenu. Les images viennent de image.tmdb.org, qui reçoit votre adresse IP.</li>
<li><strong>Aide à la recherche.</strong> Cette option est désactivée par défaut. Si vous l’activez, le texte de votre recherche est envoyé à notre service, puis à Mistral AI lorsque ce prestataire est configuré.</li>
<li><strong>Recherche vocale.</strong> Le service de reconnaissance d’Android traite votre voix selon ses propres règles. VIRA TV reçoit le texte reconnu.</li>
<li><strong>Images promotionnelles.</strong> L’accueil peut afficher une image fournie par notre service, toujours marquée « Publicité ». Vous pouvez la fermer pendant 7 jours ou couper ces images dans les réglages. VIRA TV n’intègre aucune régie publicitaire et n’utilise pas l’identifiant publicitaire d’Android.</li>
</ul>
<h2>6. Diffusion sur un écran</h2>
<p>VIRA TV utilise votre réseau local pour trouver un écran et lui transmettre la lecture. Certaines diffusions passent par notre relais HTTPS, qui reçoit l’adresse complète du flux, y compris les identifiants qu’elle peut contenir. Google Cast envoie aussi à Google des événements techniques de découverte et de session.</p>
<h2>7. Destinataires et sécurité</h2>
<p>Selon les fonctions que vous utilisez, vos données sont traitées par 7 MOTION, Cloudflare, Google, The Movie Database, Mistral AI, vos fournisseurs de listes et l’administrateur qui vous attribue une liste à distance. Certains de ces prestataires peuvent traiter des données hors de votre pays.</p>
<p>Les échanges avec notre service utilisent HTTPS ou WSS. Ils ne sont pas chiffrés de bout en bout.</p>
<h2>8. Conservation et suppression</h2>
<p>Vous pouvez retirer vos listes et vos profils dans l’application, ou effacer ses données dans les réglages Android. Supprimez séparément vos enregistrements et leurs copies dans la galerie. Désinstaller l’application n’efface pas les données enregistrées par notre service.</p>
<p>Le service conserve la fiche de l’installation, les informations de connexion, l’inventaire, les chaînes récentes, les listes attribuées et le dernier journal reçu, pour le fonctionnement et l’assistance. Aucun délai maximal d’effacement automatique n’est garanti.</p>
<p>Pour demander l’accès à vos données, leur correction ou leur suppression, écrivez à <a href="mailto:lionel930031@gmail.com">lionel930031@gmail.com</a> en indiquant le code EM affiché dans l’application. N’envoyez jamais votre mot de passe ni votre lien M3U complet.</p>
<h2>9. Cette page</h2>
<p>Cette page est hébergée par Cloudflare, qui reçoit votre adresse IP et les informations de connexion nécessaires pour l’afficher et la protéger. Elle ne contient ni formulaire, ni cookie publicitaire, ni outil de mesure d’audience. Nous la mettrons à jour si ces pratiques changent.</p>`;

const en = `<h1>Privacy policy — VIRA TV</h1>
<p><small>Updated 1 January 2027</small></p>
<h2>1. VIRA TV and contact</h2>
<p>VIRA TV is a media player for Android devices, published by 7 MOTION on Google Play. You play your own M3U or Xtream playlists without creating an account. VIRA TV does not provide channels, films or subscriptions.</p>
<p>For any question about your data, email <a href="mailto:lionel930031@gmail.com">lionel930031@gmail.com</a>.</p>
<h2>2. What stays on your device</h2>
<p>Your playlists, provider credentials, profiles, favourites, programme guide, settings and viewing history are stored on your device.</p>
<p>If you record a programme, the original file stays in the app’s storage. VIRA TV then creates an MP4 copy in the device’s video gallery. Apps that you allow to read your videos can see this copy.</p>
<h2>3. Your sources</h2>
<p>When you import or refresh a playlist, load artwork or watch content, your source servers receive your IP address, the requests and, if needed, your provider credentials. A stream link can contain a password. With an HTTP source, this information travels unencrypted. Choose HTTPS when your provider offers it.</p>
<h2>4. Data sent to our service</h2>
<p>VIRA TV automatically contacts our service api.zuno8k.com, hosted by Cloudflare. It receives:</p>
<ul>
<li><strong>Installation identity.</strong> An identifier and a key specific to the installation, and the code starting with EM shown in the app. The service verifies the key using its fingerprint.</li>
<li><strong>Device and connection.</strong> The model, the Android and app versions, connection times, the IP address and the approximate country inferred from it.</li>
<li><strong>Usage.</strong> The channel being watched and the identifiers of up to 50 recent channels.</li>
<li><strong>Playlist inventory.</strong> For up to five playlists: type, name, server, number of channels and active status. An Xtream username may be included when this is sent; the service removes it before storing the inventory. The password is not included.</li>
<li><strong>Playlists assigned remotely.</strong> If you have your device linked with its code, the service stores the playlist address and its credentials so that it can deliver them to the app. It also keeps a record of these assignments.</li>
<li><strong>Your feedback.</strong> If you send feedback from the app, its rating and text.</li>
</ul>
<p>This data is used to recognise your installation, synchronise your settings and playlists, help you when something fails and prevent misuse. The app has no setting to stop these exchanges, except for the diagnostic log described below.</p>
<h2>5. Your choices in the app</h2>
<ul>
<li><strong>Diagnostic log.</strong> Sending the technical log to support is on by default. It contains startup and playback events, errors and decoder information. The app masks stream addresses and credentials before sending it. The log stays linked to your installation code. You can turn this off in Settings → Extras → Log to support.</li>
<li><strong>Film artwork.</strong> If you enable TMDB artwork, our service queries The Movie Database with the title, year, language and content type. Images come from image.tmdb.org, which receives your IP address.</li>
<li><strong>Search assistance.</strong> This option is off by default. If you enable it, your search text is sent to our service and then to Mistral AI when that provider is configured.</li>
<li><strong>Voice search.</strong> Android’s speech recognition service processes your voice under its own rules. VIRA TV receives the recognised text.</li>
<li><strong>Promotional images.</strong> The home screen may show one image supplied by our service, always labelled “Ad”. You can close it for 7 days or turn these images off in the settings. VIRA TV includes no advertising network and does not use the Android advertising ID.</li>
</ul>
<h2>6. Casting to a screen</h2>
<p>VIRA TV uses your local network to find a screen and send it the playback. Some sessions go through our HTTPS relay, which receives the full stream address, including any credentials it contains. Google Cast also sends technical discovery and session events to Google.</p>
<h2>7. Recipients and security</h2>
<p>Depending on the features you use, your data is processed by 7 MOTION, Cloudflare, Google, The Movie Database, Mistral AI, your playlist providers and the administrator who assigns you a playlist remotely. Some of these providers may process data outside your country.</p>
<p>Connections to our service use HTTPS or WSS. They are not end-to-end encrypted.</p>
<h2>8. Retention and deletion</h2>
<p>You can remove your playlists and profiles in the app, or clear its data in Android settings. Delete your recordings and their gallery copies separately. Uninstalling the app does not erase the data stored by our service.</p>
<p>The service keeps the installation record, connection information, inventory, recent channels, assigned playlists and the last log received, for operation and support. No maximum automatic deletion period is guaranteed.</p>
<p>To request access to your data, its correction or its deletion, email <a href="mailto:lionel930031@gmail.com">lionel930031@gmail.com</a> and include the EM code shown in the app. Never send your password or your full M3U link.</p>
<h2>9. This page</h2>
<p>This page is hosted by Cloudflare, which receives your IP address and the connection details needed to display and protect it. It contains no form, advertising cookie or audience measurement tool. We will update it if these practices change.</p>`;

const home = `<h1>VIRA TV</h1>
<p>Lecteur multimédia pour appareils Android, publié par 7 MOTION. Vous lisez vos propres listes ; aucune chaîne n’est fournie.</p>
<p lang="en">Media player for Android devices, published by 7 MOTION. You play your own playlists; no channels are provided.</p>
<p><a href="/privacy/fr">Politique de confidentialité</a> · <a href="/privacy/en" lang="en">Privacy policy</a></p>
<p>Contact : <a href="mailto:lionel930031@gmail.com">lionel930031@gmail.com</a></p>`;

const nav = '<nav><a href="/privacy/fr" lang="fr">Français</a><a href="/privacy/en" lang="en">English</a></nav>';
const page = (lang, title, body) => `<!doctype html><html lang="${lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${title}</title><style>${css}</style></head><body><main>${body}</main></body></html>`;
const pages = {
  '/': page('fr', 'VIRA TV', home),
  '/privacy/fr': page('fr', 'Politique de confidentialité — VIRA TV', nav + fr),
  '/privacy/en': page('en', 'Privacy policy — VIRA TV', nav + en),
  '/privacy': page('fr', 'Politique de confidentialité / Privacy policy — VIRA TV', `${nav}<section>${fr}</section><hr><section lang="en">${en}</section>`),
};
const reply = (body, type, seconds, extra) => new Response(body, { headers: { 'Content-Type': type, 'Cache-Control': `public, max-age=${seconds}`, 'X-Content-Type-Options': 'nosniff', ...extra } });

function playlist(origin) {
  const live = [1, 2, 3].map(n => `#EXTINF:-1 tvg-id="vira-demo-${n}" group-title="VIRA TV Demo",VIRA Demo Live ${n}\n${origin}/live/direct${n}.m3u8`);
  return ['#EXTM3U', ...live, `#EXTINF:-1 group-title="VIRA TV Demo Movies",VIRA Demo Movie\n${origin}/media/film1.mp4`, ''].join('\n');
}

// Direct glissant : six segments de quatre secondes, calculés à partir de l'heure.
function live(name, origin) {
  const total = LOOPS[name], first = Math.floor(Date.now() / 4000) - 6, start = first % total;
  const out = ['#EXTM3U', '#EXT-X-VERSION:3', '#EXT-X-TARGETDURATION:4', `#EXT-X-MEDIA-SEQUENCE:${first}`,
    `#EXT-X-DISCONTINUITY-SEQUENCE:${Math.floor(first / total) + (start ? 1 : 0)}`];
  for (let i = 0; i < 6; i++) {
    const index = (first + i) % total;
    if (index === 0) out.push('#EXT-X-DISCONTINUITY');
    out.push('#EXTINF:4.000,', `${origin}/media/${name}/${String(index).padStart(3, '0')}.ts?n=${first + i}`);
  }
  return out.join('\n') + '\n';
}

export default {
  async fetch(request) {
    if (request.method !== 'GET' && request.method !== 'HEAD') return new Response('Method not allowed', { status: 405, headers: { Allow: 'GET, HEAD' } });
    const { origin, pathname } = new URL(request.url);
    const path = pathname.replace(/\/+$/, '') || '/';
    if (Object.hasOwn(pages, path)) return reply(pages[path], 'text/html; charset=utf-8', 300, { 'Referrer-Policy': 'no-referrer', 'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" });
    if (path === '/demo.m3u') return reply(playlist(origin), 'audio/x-mpegurl; charset=utf-8', 60);
    const direct = path.match(/^\/live\/(direct[123])\.m3u8$/);
    if (direct) return reply(live(direct[1], origin), 'application/vnd.apple.mpegurl', 1);
    const media = path.match(/^\/media\/(direct[123]\/\d{3}\.ts|film1\.mp4)$/);
    if (media) {
      const range = request.headers.get('Range');
      const source = await fetch(MEDIA + media[1], { headers: range ? { Range: range } : {}, cf: { cacheEverything: true, cacheTtl: 86400 } });
      if (!source.ok) return new Response('Not found', { status: 404 });
      const headers = { 'Content-Type': media[1].endsWith('.ts') ? 'video/mp2t' : 'video/mp4', 'Cache-Control': 'public, max-age=86400', 'Accept-Ranges': 'bytes' };
      for (const name of ['Content-Length', 'Content-Range']) if (source.headers.has(name)) headers[name] = source.headers.get(name);
      return new Response(request.method === 'HEAD' ? null : source.body, { status: source.status, headers });
    }
    return new Response('Not found', { status: 404 });
  },
};
