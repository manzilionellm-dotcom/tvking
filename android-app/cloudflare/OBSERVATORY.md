# Reconnaissance des produits et fraîcheur des relevés

`online_support.js` appartient à l’assemblage Cloudflare. Pour préserver les autres modules, exécuter `python3 prepare_observatory.py EXPORT_JS SORTIE_NEUVE` sur une copie privée hors Git. L'adaptateur vérifie la révision du module et les points d'insertion. Vérifier par `node verify_observatory.mjs SORTIE_NEUVE` et `node --test novatube4k-panel.test.mjs`. Aucun transfert de la copie ou changement de schéma.

- Une association d'installation avec clé enregistrée peut compléter l'absence de paquet. Un conflit de produits ou de paquet laisse le signal non identifié. ZUNO possède ses propres identifiants. Le code ne choisit jamais une application en fonction de son numéro de version.
- La fenêtre de 90 secondes reste inchangée. Un contrôle de licence ne modifie ni la chaîne ni l'horodatage d'un relevé frais. Un second relevé réel peut effacer la chaîne quand la lecture s'arrête. Les erreurs d'écriture du signal produisent un avertissement fixe sans identifiant.
- Aucune réattribution des agrégats historiques. L'intervalle de collecte du parc, de cinq minutes, peut manquer les lectures courtes. Le rapport mesuré sur les chaînes renseignées ne quantifie pas la couverture de toutes les tentatives de démarrage.

Pour tester les contrats d'alertes dans une copie assemblée, exécuter depuis le répertoire du Worker
`ATLAS_EXPORT_DIR=/chemin/prive PANEL_ALERTS_TEST_ENTRY="$PWD/test_support/export_bindings.mjs" node --test --test-isolation=none panel-alerts.test.mjs`. L'adaptateur instancie les classes de la copie avec un stockage local isolé. Ce test n'exerce ni la persistance distribuée ni les connexions aux TV.
