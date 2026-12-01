// Commerce réservé à l'édition téléphone de ZUNO. Le produit ne change jamais
// quand le propriétaire modifie un tarif : les anciens acheteurs le restaurent.
export const PRODUCT_ID = 'zuno_mobile_lifetime';
const PACKAGE = 'com.sevenmotion.tv.seven_tv';
const OPTION = 'lifetime';
const MODE_KEY = 'zuno:mobile:commerce:mode';
const LOCK_KEY = 'zuno:mobile:commerce:edit';
const PUBLISHER = 'https://androidpublisher.googleapis.com/androidpublisher/v3/applications/' + PACKAGE;
const OAUTH = 'https://oauth2.googleapis.com/token';

export class CommerceError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function encode64(bytes) {
  return btoa(String.fromCharCode(...bytes)).replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '');
}

// Le secret JSON est fourni par le binding Worker, jamais par le téléphone.
// Hôtes et package sont fixés ici : aucun appel sortant ne suit des paramètres
// de destination ou une URL fournie par un client.
async function publisherClient(env) {
  try {
    const { client_email, private_key } = JSON.parse(env.ZUNO_GOOGLE_PLAY_SERVICE_ACCOUNT);
    const raw = atob(private_key.replace(/-----[^-]+-----|\s/g, ''));
    const key = await crypto.subtle.importKey('pkcs8', Uint8Array.from(raw, c => c.charCodeAt(0)),
      { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['sign']);
    const now = Math.floor(Date.now() / 1000);
    const encode = object => encode64(new TextEncoder().encode(JSON.stringify(object)));
    const unsigned = encode({ alg: 'RS256', typ: 'JWT' }) + '.' + encode({
      iss: client_email, scope: 'https://www.googleapis.com/auth/androidpublisher',
      aud: OAUTH, iat: now, exp: now + 300,
    });
    const signature = await crypto.subtle.sign('RSASSA-PKCS1-v1_5', key, new TextEncoder().encode(unsigned));
    const response = await fetch(OAUTH, { method: 'POST', redirect: 'error', signal: AbortSignal.timeout(8000),
      body: new URLSearchParams({ grant_type: 'urn:ietf:params:oauth:grant-type:jwt-bearer',
        assertion: unsigned + '.' + encode64(new Uint8Array(signature)) }) });
    if (!response.ok) throw Error();
    const { access_token } = await response.json();
    if (!access_token) throw Error();
    return async (path, { method = 'GET', body, missing = false } = {}) => {
      const reply = await fetch(PUBLISHER + path, { method, redirect: 'error', signal: AbortSignal.timeout(9000),
        headers: { Authorization: 'Bearer ' + access_token, 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body) });
      if (missing && (reply.status === 404 || reply.status === 410)) return null;
      if (!reply.ok) {
        if (reply.status === 400) throw new CommerceError(400, 'Google Play a refusé les paramètres du produit.');
        throw new CommerceError(503, 'Google Play indisponible ou autorisation du compte de service insuffisante.');
      }
      return reply.json();
    };
  } catch {
    throw new CommerceError(503, 'Connexion au compte de service Google Play indisponible.');
  }
}

export async function readMobileCommerce(env) {
  const row = await env.DB.prepare('SELECT value FROM app_config WHERE key = ?').bind(MODE_KEY).first();
  return { mode: row?.value === 'paid' ? 'paid' : 'free', productId: PRODUCT_ID };
}

const getProduct = call => call('/oneTimeProducts/' + PRODUCT_ID, { missing: true });
function optionOf(product) {
  return product?.purchaseOptions?.find(option => option.purchaseOptionId === OPTION && option.buyOption);
}

function priceText(price) {
  const fraction = String(price.nanos || 0).padStart(9, '0').replace(/0+$/, '');
  return (price.units || '0') + (fraction ? '.' + fraction : '');
}

export function parseRegionPrice(input) {
  const { region, currency, amount } = input || {};
  if (typeof region !== 'string' || !/^[A-Z]{2}$/.test(region) ||
      typeof currency !== 'string' || !/^[A-Z]{3}$/.test(currency) ||
      typeof amount !== 'string' || !/^(0|[1-9][0-9]{0,8})(\.[0-9]{1,4})?$/.test(amount)) {
    throw new CommerceError(400, 'Indiquez le pays, la devise et un prix décimal positif.');
  }
  const [units, fraction = ''] = amount.split('.');
  const nanos = Number(fraction.padEnd(9, '0'));
  if (units === '0' && nanos === 0) throw new CommerceError(400, 'Le prix doit être supérieur à zéro.');
  return { region, price: { currencyCode: currency, units, nanos } };
}

export function regionalPrices(product) {
  const option = optionOf(product);
  return { active: option?.state === 'ACTIVE', prices: (option?.regionalPricingAndAvailabilityConfigs || [])
    .filter(row => row.availability === 'AVAILABLE' && row.price && Number(priceText(row.price)) > 0)
    .map(row => ({ region: row.regionCode, currency: row.price.currencyCode, amount: priceText(row.price) })) };
}

export async function fetchMobilePrices(env) {
  return regionalPrices(await getProduct(await publisherClient(env)));
}

// Le PATCH Google modifie une liste. Une réservation D1 atomique sérialise
// les éditions provenant du panel, y compris deux navigateurs différents.
async function editCatalog(env, action) {
  const token = crypto.randomUUID();
  const lock = JSON.stringify({ token, until: Date.now() + 120000 });
  const result = await env.DB.prepare(
    'INSERT INTO app_config(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value ' +
    "WHERE json_extract(value,'$.until') <= ?"
  ).bind(LOCK_KEY, lock, Date.now()).run();
  if (!result.meta?.changes) throw new CommerceError(409, 'Une modification du catalogue est en cours.');
  try { return await action(); }
  finally { await env.DB.prepare('DELETE FROM app_config WHERE key = ? AND value = ?').bind(LOCK_KEY, lock).run(); }
}

export async function saveMobilePrice(env, input) {
  const { region, price } = parseRegionPrice(input);
  return editCatalog(env, async () => {
    const call = await publisherClient(env);
    const product = await getProduct(call);
    const converted = await call('/pricing:convertRegionPrices', { method: 'POST', body: { price } });
    if (converted.convertedRegionPrices?.[region]?.price?.currencyCode !== price.currencyCode)
      throw new CommerceError(400, 'Le pays et la devise ne correspondent pas au catalogue Google Play.');
    const option = optionOf(product);
    if (product && !option)
      throw new CommerceError(409, 'Le produit existant ne comporte pas l’option d’achat lifetime.');
    const row = { regionCode: region, availability: 'AVAILABLE', price };
    const target = option || { purchaseOptionId: OPTION, buyOption: { legacyCompatible: true } };
    const regions = (target.regionalPricingAndAvailabilityConfigs || []).filter(p => p.regionCode !== region);
    const options = (product?.purchaseOptions || [target]).map(entry => {
      const { state: _outputOnly, ...fields } = entry;
      return entry.purchaseOptionId === OPTION ? { ...fields, regionalPricingAndAvailabilityConfigs: [...regions, row] } : fields;
    });
    const version = product?.regionsVersion?.version || converted.regionVersion?.version;
    if (!version) throw new CommerceError(503, 'Version régionale Google Play indisponible.');
    const query = new URLSearchParams({ updateMask: 'purchaseOptions', 'regionsVersion.version': version, allowMissing: String(!product) });
    const body = { packageName: PACKAGE, productId: PRODUCT_ID, purchaseOptions: options };
    if (!product) body.listings = [
      { languageCode: 'en-US', title: 'ZUNO Mobile lifetime access', description: 'One-time unlock of the ZUNO mobile player. Media sources are provided by the user.' },
      { languageCode: 'fr-FR', title: 'ZUNO Mobile à vie', description: 'Déblocage définitif du lecteur ZUNO Mobile. Les sources sont ajoutées par l’utilisateur.' },
    ];
    const saved = await call('/onetimeproducts/' + PRODUCT_ID + '?' + query, { method: 'PATCH', body });
    return regionalPrices(saved);
  });
}

export async function saveMobileMode(env, mode) {
  if (mode !== 'free' && mode !== 'paid') throw new CommerceError(400, 'Mode commercial invalide.');
  return editCatalog(env, async () => {
    if (mode === 'paid') {
      const call = await publisherClient(env);
      const summary = regionalPrices(await getProduct(call));
      if (!summary.prices.length) throw new CommerceError(409, 'Enregistrez au moins un tarif disponible sur Google Play.');
      if (!summary.active) {
        await call('/oneTimeProducts/' + PRODUCT_ID + '/purchaseOptions:batchUpdateStates', {
          method: 'POST', body: { requests: [{ activatePurchaseOptionRequest: {
            packageName: PACKAGE, productId: PRODUCT_ID, purchaseOptionId: OPTION,
          } }] },
        });
        if (!regionalPrices(await getProduct(call)).active)
          throw new CommerceError(409, 'Google Play n’a pas encore confirmé l’activation du produit.');
      }
    }
    await env.DB.prepare('INSERT INTO app_config(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value')
      .bind(MODE_KEY, mode).run();
    return { mode, productId: PRODUCT_ID };
  });
}

// Un achat attribué par Google au package et à ce produit reste indépendant
// du tarif courant. Le client acquitte ensuite la livraison avec Play Billing.
export function ownsLifetime(purchase) {
  return purchase?.purchaseStateContext?.purchaseState === 'PURCHASED' &&
    purchase.productLineItem?.some(item => {
      const details = item.productOfferDetails;
      return item.productId === PRODUCT_ID && !details?.rentOfferDetails &&
        details?.consumptionState === 'CONSUMPTION_STATE_YET_TO_BE_CONSUMED' && details.refundableQuantity > 0;
    }) === true;
}

export async function verifyMobilePurchase(env, input) {
  if (input?.productId !== PRODUCT_ID || typeof input.purchaseToken !== 'string' ||
      !/^[A-Za-z0-9._~+=\/-]{1,4096}$/.test(input.purchaseToken))
    throw new CommerceError(400, 'Reçu Google Play invalide.');
  const call = await publisherClient(env);
  const purchase = await call('/purchases/productsv2/tokens/' + encodeURIComponent(input.purchaseToken), { missing: true });
  return { entitled: ownsLifetime(purchase) };
}

export async function commerceBody(request) {
  // La taille est contrôlée aussi pour les requêtes sans Content-Length.
  const reader = request.body?.getReader();
  if (!reader) throw new CommerceError(400, 'Requête JSON vide.');
  const decoder = new TextDecoder();
  let text = '', size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > 8192) { await reader.cancel(); throw new CommerceError(413, 'Requête trop longue.'); }
    text += decoder.decode(value, { stream: true });
  }
  try { return JSON.parse(text + decoder.decode()); }
  catch { throw new CommerceError(400, 'Requête JSON invalide.'); }
}
