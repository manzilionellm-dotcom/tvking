# Diagnostic technique privé

Le panel adresse une requête POST JSON à `/api/v1/diagnostic`. Le corps contient uniquement le champ texte `query`. Une chaîne vide donne le bilan du parc. Une MAC canonique ou compacte, un identifiant exact de client, d'appareil, de commande, de jumelage ou de trace cherche une fiche. Les codes actifs à six et sept chiffres sont transmis dans le corps, sans les enregistrer. L'opération ne consomme aucun code et ne déclenche aucune action TV.

La vérification de session et du rôle actuel passe par le point d'entrée historique. Accès réservé au propriétaire. Le quota D1 limite à dix recherches de codes et soixante autres lectures par minute et par compte. Une panne de quota entraîne une indisponibilité. Les réponses sont privées, sans cache. Pas d'adresse IP, d'URL fournisseur, de clé ni de contenu de journal dans la fiche. L'interface efface la saisie et le résultat à la fermeture.

## Interprétation

- Les 20 dernières opérations, les cinq dernières révisions et dix étapes de jumelage par produit restent distinctes. Une importation est confirmée uniquement par `import_completed`. Une réception horodatée à l'identique du résultat final ne constitue pas un temps de transmission distinct.
- La fenêtre d'analyse est de sept jours, sauf la surveillance de la lecture en cours sur 90 secondes. Les temps moyens sont pondérés par les premières images remontées. Seuls les rapports Emotion liés par le pseudonyme du module installé renseignent ces moyennes. Une activité récente ne garantit pas une connexion ouverte.
- Le classement de dégradation compare les taux par groupes identifiés à partir de 20 mesures. Un score sous 70 est dégradé. À partir de 40 % de mesures dégradées, le diagnostic recommande une enquête. Seuils exploratoires, à calibrer sur des données ultérieures. Un groupe peut comprendre plusieurs mesures du même appareil.
- Les échéances ne prédisent pas à elles seules le non-renouvellement. Sans cible validée ou comparaison causale, les mises à jour et l'efficacité des corrections restent indéterminées.
- La recherche est limitée aux cinq premières fiches d'un client. Les anciennes installations sans table de jumelage ne peuvent pas résoudre les codes de cette application. Une référence non unique exige de poursuivre avec la MAC.

## Contrôle local

Exécuter `node --test --test-isolation=none diagnostic.test.mjs`, puis `node diagnostic.bench.mjs` sous Node 24. Le banc simule la porte d'authentification, les appels SQLite et 100 à 100 000 fiches. Chaque palier compare 50 mesures après cinq échauffements avec et sans un index partiel local. Aucun index n'est installé par le Worker.

L'adaptateur `python3 prepare_diagnostic.py EXPORT_JS SORTIE_NEUVE` travaille hors dépôt et hors ligne sur des modules privés déjà exportés. Pour tester cette copie, définir `ATLAS_DIAGNOSTIC_ENTRY` sur son `emotiontv-main.js` et relancer les tests. Conserver la version précédente de l'assemblage. Il n'y a pas de migration métier à annuler.
