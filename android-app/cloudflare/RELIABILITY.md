# Vérifier les traces et les sauvegardes

## Portée

Les erreurs du routeur administratif conservent une catégorie, un groupe de routes et une référence serveur également renvoyée sur les erreurs internes. Les textes d’exception, les identifiants de session et les en-têtes libres ne sont plus recopiés par ces chemins. L’audit central conserve les références métier nécessaires dans leurs colonnes dédiées et ne reprend que des faits structurés pour les valeurs avant et après. Les lectures du journal de la TV appliquent aussi le filtre aux anciens textes, sans réécrire les lignes existantes. Ce filtrage réduit le risque lié aux champs connus. Il ne garantit pas la détection de données personnelles arbitraires dans du texte libre. Les autres collecteurs de la plateforme doivent rester audités séparément.

Les événements d’un revendeur dans la chronologie sont limités aux cibles autorisées. Le panneau peut continuer à retrouver les ordres par référence. Un identifiant de corrélation commun à plusieurs appareils n’étend jamais le périmètre des cibles.

## Export et restauration

L’API propriétaire conserve le schéma historique `version: 1` et ses tableaux. L’export contient encore des données clients et des références commerciales. Le réserver au propriétaire, le protéger au repos et ne jamais le verser dans Git. Le champ `restorable` vaut `false` car cet export est filtré, partiel et produit par plusieurs lectures. Les tables optionnelles absentes figurent dans `absent_tables`. Une erreur de lecture invalide le téléchargement avec HTTP 503. Des clés de configuration et les métadonnées privées de paiement sont volontairement exclues.

Le scénario `node --test --test-isolation=none restore.test.mjs` construit une base locale éphémère. Il effectue une sauvegarde SQLite dans un fichier, modifie la source de test et crée une seconde base par restauration. Il contrôle l’intégrité, les clés étrangères, le contenu de huit tables, le déchiffrement d’une donnée fictive, l’état d’une commande et le fonctionnement d’un déclencheur d’alerte. Les fichiers de test sont temporaires. Ce scénario ne lit ni D1 distante ni export réel.

Avant toute mise en service, vérifier côté Cloudflare la rétention D1 et la récupération indépendante des clés, puis mesurer une restauration supervisée dans un environnement isolé. Vérifier également les objets durables, les révisions, la révocation des sessions et l’absence de renvoi involontaire de notifications. Aucun changement de rétention, tâche planifiée ni restauration distante n’est activé ici.

## Procédure locale

Sous Node 24, depuis `android-app/cloudflare`, exécuter les commandes suivantes.

```sh
node --test *.test.mjs
node --test --test-isolation=none reliability.test.mjs restore.test.mjs
node worker_security.smoke.mjs
node api_v1_robustesse.smoke.mjs
node panel_security.audit.mjs
```

Le dernier scénario vérifie le refus de l’ancienne origine et l’autorisation de l’origine Atlas. Son double de D1 prend en charge les lots de création des contraintes avant d’exercer les assertions de rôle. Les transactions et restaurations utilisent SQLite dans les tests dédiés.

Pour travailler sur une copie privée d’un export vérifié, hors Git, exécuter `python3 prepare_reliability.py EXPORT_JS SORTIE_NEUVE`, puis `node verify_reliability.mjs SORTIE_NEUVE`. Le script contrôle les empreintes des fonctions ciblées et préserve les autres modules. Il ne déploie rien.

## Retour arrière

Revenir à la version précédente du code. Ce lot ne modifie aucun schéma, aucun abonnement et aucune donnée métier persistée. Les traces nouvellement expurgées ne permettent pas de reconstituer le texte privé supprimé. Restaurer l’ancienne version réintroduirait les risques d’exposition et d’export incomplet.
