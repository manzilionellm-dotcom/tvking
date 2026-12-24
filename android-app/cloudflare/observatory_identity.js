// Ne déduire aucun produit de la version, du fabricant ou d'un préfixe MAC.
// L'association à une installation est une indication de produit enregistré.
// Elle ne vaut jamais permission d'accès et ne crée aucune mesure de lecture.
const sources = [
  ['novatube4k_devices', 'n', 'device_key_hash', 'NovaTube / MaxTube'],
  ['emotiontv_devices', 'etv', 'device_key_hash', 'Emotion TV'],
  ['zuno125_devices', 'zu', 'key_hash', 'ZUNO'],
];

export function identitySql(tables, packages) {
  const available = sources.filter(([name]) => tables.has(name));
  // ZUNO possède ses propres identifiants z125, sans clé étrangère vers
  // devices.id. Seule une association terminée comporte une clé installée.
  const joins = available
    .map(
      ([name, alias]) =>
        `LEFT JOIN ${name} ${alias} ON ${alias}.mac=COALESCE(p.mac,d.mac)${alias === 'zu' ? '' : ' AND ' + alias + '.device_id=d.id'}`,
    )
    .join(' ');
  const known = available.map(([, alias, col, title]) => ({
    condition: `NULLIF(${alias}.${col},'') IS NOT NULL`,
    title,
  }));
  const declared = `CASE r.package_name ${packages} ELSE 'Non identifiée' END`;
  const count = known.map((x) => '(' + x.condition + ')').join('+') || '0';
  // Le paquet est déclaré par le client. Si deux installations se disputent
  // la même adresse, ou si le paquet les contredit, on refuse de trancher.
  const allowed = known
    .map(
      ({ condition, title }) =>
        `WHEN ${condition} AND (r.package_name IS NULL OR (${declared})='${title}') THEN '${title}'`,
    )
    .join(' ');
  const product = `CASE WHEN (${count})=0 THEN ${declared}
    WHEN (${count})>1 THEN 'Non identifiée'
    ${allowed} ELSE 'Non identifiée' END`;
  const nova = known.find((k) => k.title === 'NovaTube / MaxTube');
  return { joins, product, nova: nova ? `(${nova.condition} AND (${count})=1)` : '0' };
}
