# Atlas — audit des 13 entrées de configuration

Référence : les 13 options listées dans la mission (DNS, utilisateurs MAC, code
d'activation, expiration, démo, notifications, longueur MAC, thèmes, écran de
connexion, publicité, TMDB API, mises à jour, configuration). Les captures 5 et 6
du panneau de référence n'ont pas été reçues : la comparaison porte sur ces noms
et sur le code réel de cette branche, pas sur une image.

Statuts : **fonctionnelle** = écran et route existaient déjà et marchent ;
**codée ici** = ajoutée par cette PR ; **à relier** = existait mais n'était pas
accessible depuis Configuration (désormais relié). Aucune entrée décorative.

| # | Entrée | Où dans Atlas | Statut | Rôle | Effet côté app (route lue) |
|---|---|---|---|---|---|
| 1 | DNS / Sources | Chaînes → Serveurs (`/servers`) | fonctionnelle, à relier → reliée | propriétaire | `GET /api/servers` |
| 2 | Utilisateurs / appareils MAC | Activation → Appareils (`/devices`) | fonctionnelle, à relier → reliée | propriétaire ; revendeur limité à ses appareils | — (lecture) |
| 3 | Code d'activation | Activer un appareil (`/activate`) | fonctionnelle, à relier → reliée | propriétaire ; revendeur avec crédits | `GET /api/status/:mac` |
| 4 | Expiration | Activations → Modifier la date | codée ici | propriétaire | `GET /api/status/:mac` |
| 5 | Démo | Tarifs → durée d'essai (`/tarifs`) | fonctionnelle, à relier → reliée | propriétaire | `GET /api/pricing` (`trialDays`) |
| 6 | Notifications | Contenu → Notifications | fonctionnelle, à relier → reliée | propriétaire | `GET /api/announcement` (lecture au démarrage, aucun push) |
| 7 | Longueur d'affichage MAC | Configuration Atlas | codée ici | super-admin | — (liste Appareils du panel ; MAC stockées inchangées) |
| 8 | Thèmes de l'app | Contenu → Thème (par plateforme) | fonctionnelle, à relier → reliée | propriétaire | `GET /api/theme?platform=` |
| 9 | Écran de connexion | Configuration Atlas | codée ici | super-admin | `GET /api/activation-appearance` (écran d'activation TV Flutter, adaptateur inclus) |
| 10 | Paramètres publicitaires | Contenu → Publicité | fonctionnelle, à relier → reliée | propriétaire | `GET /api/ad` |
| 11 | TMDB API | Contenu → TMDB API (super-admin) | codée ici ; activation réelle **bloquée** | super-admin | `GET /api/home-cinema` (désactivé sans jeton serveur ni licence) |
| 12 | Gestion des mises à jour | Mise à jour forcée + Applications | fonctionnelle, à relier → reliée | propriétaire | `GET /api/app-version` |
| 13 | Configuration | Système → Configuration Atlas | codée ici | super-admin | regroupe les 12 autres |

Aucune entrée « à coder » ne reste au niveau du Worker : les 13 routes existent,
contrôlent le rôle côté serveur et relisent la valeur enregistrée.

## Preuve sur données fictives

`cloudflare/atlas_preview_check.test.mjs` exécute le vrai Worker contre une base
SQLite jetable (schéma + migrations du dépôt), avec un secret de signature inventé,
un revendeur, un client et une MAC fictifs. Pour chaque entrée : anonyme 401,
revendeur 403 ou cloisonné, sauvegarde, relecture après fermeture/réouverture de la
base, puis lecture de la route publique de l'app. Résultat local : **13/13**.

### Résultat CI — workflow « Atlas — contrôles de revue (données fictives) »

Run `48893039513` sur `904ba20` (12 décembre 2026, 00 h 06, heure de Stockholm) :

- Worker : **29/29** tests Node (13 entrées + synthèse + 15 tests existants).
- Panel : build Vite/TypeScript réussi, **50/50** tests Vitest.
- Parcours Chromium (Playwright) sur le panel compilé servi avec ce Worker et la base
  fictive : **22/22** contrôles. Les 12 écrans s'ouvrent pour le propriétaire ;
  Configuration (longueur MAC 6, écran de connexion activé, titre et style Ambre)
  est enregistrée puis relue après rechargement ; `/api/activation-appearance`
  renvoie la valeur ; la liste Appareils affiche `••:00:00:A1` alors que la fiche
  garde la MAC complète ; l'échéance d'une licence fictive est modifiée depuis
  Activations, relue après rechargement et lue par l'app (`paid_until` de
  `/api/status/:mac`) ; un revendeur ne voit ni Configuration, ni TMDB, ni DNS
  (redirection et API 403).
- 15 captures et `atlas-tour.json` sont copiés dans le journal du job (base64 vérifié
  par SHA-256), en plus de l'artefact `atlas-fictive-evidence`.

Correctif trouvé par ces captures : dans TMDB API → Carrousel cinéma, la durée, le
format d'aperçu, le type et l'ID TMDB avaient un fond blanc et un texte clair
illisible ; ils reprennent le fond sombre de la Configuration. Dans la base fictive,
le serveur semé par la migration 007 reçoit une adresse `exemple.test` pour qu'aucun
DNS réel n'apparaisse dans les captures (migration et production inchangées).

Ce n'est **pas** la Preview Vercel : le projet Vercel du panel (`atlas-console-k7q2`)
n'est pas accessible depuis le connecteur de cette session et aucun Worker de
Preview (ni base D1 de test) n'existe sur le compte Cloudflare ; le seul Worker est
celui de production, volontairement non touché. Pour une preuve dans la Preview, il
faut un Worker et une base D1 dédiés, et faire pointer `VITE_API_BASE` de la Preview
vers ce Worker.

## Limites

- TMDB : aucun jeton ni licence commerciale confirmée → import réel non testé.
- Écran de connexion : l'effet visuel ne concerne que l'écran d'activation TV Flutter
  (adaptateur de cette PR) ; Emotion TV n'a pas cet écran.
- Aucune MAC, licence réelle, DNS public ni secret de production n'a été lu ou modifié.
