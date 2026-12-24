# Préparer les préférences d'un bouquet hors ligne

Cet outil Node local traite un export de métadonnées autorisées par profil. Il ne lit aucune playlist, aucun lien de flux, aucune base TV ni clé Gold. La commande `apply` produit un nouveau fichier de préférences, sans installer quoi que ce soit sur une TV. L'accès aux fichiers et la validation des droits de la famille restent sous la responsabilité de l'opérateur. Les empreintes servent à détecter un changement entre deux étapes. Elles ne prouvent pas la provenance d'un export.

## Préparer les fichiers

Utiliser des pseudonymes locaux pour la famille et le profil. Ne pas fournir une sauvegarde brute. Le module Flutter `cloud_backup_repository.dart` y place les listes personnelles. Il faut un catalogue distinct et autorisé. L'outil ne collecte pas de données de lecture et ne vérifie pas les droits auprès d'un fournisseur.

Exemple de catalogue vide, sans contenu ni disponibilité présumée, dans `catalogue.json`.

```json
{"family":"foyer","profile":"junior","max_age":10,"categories":[],"channels":[],"epg":[]}
```

* `max_age` est une limite de classement de 0 à 18 définie par le responsable du profil. La fournir depuis la politique de l'appareil destinataire. Une préférence ne peut la modifier. Le verrouillage et le code parental de l'application restent en vigueur.
* `categories` contient les catégories déclarées visibles pour ce profil. Les catégories vides dans la projection sont signalées.
* Une ligne de `channels` contient `source`, `external_id`, `name`, `category`, `country` (deux lettres majuscules ou null), `language` (code de langue ou null), `authorized` (booléen), `min_age` (0 à 18 ou null), `health` et éventuellement `epg_id`. Conserver uniquement les métadonnées validées. Refuser les URL, noms de personnes, adresses, en-têtes HTTP et secrets. Les champs supplémentaires sont refusés.
* Le schéma SQLite de `playlist_database.dart` fournit `external_id`, `name` et `category`. Associer explicitement `playlist_id` à un alias `source` stable entre appareils, sans exporter les accès. Le numéro SQLite seul varie selon l'appareil. Une référence de favori est `source#external_id`. Chaque composant accepte de 1 à 128 lettres, marques, chiffres ou caractères `_.+-`. Si l'ancien favori ne contient que l'identifiant externe, ne le rattacher que si sa source est confirmée. Un identifiant M3U dérivé d'une position doit être revalidé après un réordonnancement.
* `health` suit le format de `ChannelHealthRepository`, avec `ok` booléen et `ts` en millisecondes Unix. Une sonde positive de six heures au plus est requise, ainsi que l'autorisation explicite et un classement compatible. Fournir null pour une observation indisponible ou ambiguë entre plusieurs sources. Un résultat récent ne garantit pas la lecture future.
* Chaque élément de `epg` reprend `channel_id`, `start_time` et `stop_time` de `epg_programs` en millisecondes Unix et ajoute l'alias `source`. Seule une correspondance exacte source et identifiant, avec une plage couvrant l'instant courant, vaut association. Le programme et son titre ne sont pas exportés.

Exemple de préférences initiales dans `actuel.json`. Un filtre vide admet toutes les valeurs autorisées du champ. Les filtres actifs se cumulent. Les favoris sont triés en premier sans déroger au contrôle parental.

```json
{"family":"foyer","profile":"junior","revision":0,"selection":{"countries":[],"languages":[],"categories":[],"favorites":[]}}
```

## Prévisualiser, sauvegarder et restaurer

Préparer `proposition.json` avec la même famille, le même profil et la même révision que l'état actuel. Modifier uniquement `selection`. Les fichiers de destination doivent être neufs. Examiner les éléments, les catégories vides et les motifs de rejet du fichier de prévisualisation avant de poursuivre.

```sh
node bouquets.mjs preview catalogue.json actuel.json proposition.json apercu.json
node bouquets.mjs apply catalogue.json actuel.json apercu.json suivant.json
node bouquets.mjs restore catalogue.json suivant.json - retour.json
node bouquets.mjs apply catalogue.json suivant.json retour.json restaure.json
```

La sortie garde la sélection précédente et avance la révision. Tout changement du catalogue ou de la sélection courante, toute modification du rendu et tout délai supérieur à 15 minutes imposent une nouvelle prévisualisation. Une restauration repasse les contrôles du catalogue actuel. Les favoris indisponibles restent dans les préférences sans apparaître comme chaînes disponibles.

Pour transférer des préférences plus récentes d'un autre appareil de la même famille et du même profil, utiliser le catalogue du destinataire.

```sh
node bouquets.mjs sync catalogue.json actuel.json distant.json transfert.json
node bouquets.mjs apply catalogue.json actuel.json transfert.json synchronise.json
```

Les révisions égales ou antérieures sont refusées pour ce transfert. Le processus reste manuel. Il ne fusionne pas automatiquement des modifications concurrentes et ne modifie aucun fichier d'entrée.

## Tests

`node --test --test-isolation=none bouquets.test.mjs` exerce le moteur et la ligne de commande. Les données de test sont synthétiques. Les limites sont de 64 Mio par fichier d'entrée, 100 000 chaînes et 250 000 programmes. Le traitement ne contacte aucun service et ne nécessite aucune dépendance supplémentaire.
