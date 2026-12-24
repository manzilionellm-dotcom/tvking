# Actualiser le relevé privé Atlas

Cette extension Chrome facultative lit la page affichée après un clic. Elle fonctionne sans clé API, sans navigation automatique, sans appel réseau et sans modification des comptes. Son dossier est séparé du site web Atlas.

## Utilisation

1. Sur un ordinateur de confiance, vérifier les sources. Dans Chrome, ouvrir la gestion des extensions et charger le dossier décompressé `cms8k-export` en mode développeur si son utilisation est autorisée.
2. Dans CMS-8K en anglais, ouvrir la première page de **M3U → Userlist**. Retirer les filtres et la recherche, élargir la fenêtre et garder le même tri. Choisir si possible 100 lignes par page. Après chargement, ouvrir l’extension et cliquer sur **Relever la page active**. Répéter pour chaque page dans l’ordre.
3. Répéter pour **MAG** et **E2**, même si la liste est vide. Comparer les compteurs avec le panel. Conserver le même compte durant tout le relevé. En cas de changement de compte, de tri, de journée à Stockholm ou de total, cliquer sur **Effacer** et recommencer.
4. Si souhaité, relever la première page de **Logs → Subscriptions**, triée de la plus récente à la plus ancienne. Seules les opérations de cette page seront incluses. Un rapprochement absent ou ambigu reste indéterminé.
5. Saisir éventuellement le solde de crédits juste avant **Exporter pour Atlas**. Importer le fichier JSON dans la rubrique CMS-8K et cliquer sur **Effacer** dans l’extension. Le fichier téléchargé reste sur l’ordinateur. Le protéger ou le supprimer après utilisation.

## Limites et confidentialité

Les pages sont relevées successivement. Un changement de données entre deux pages peut fausser les résultats. Les références L001, L002, etc. correspondent à l’ordre de ce relevé uniquement. Vérifier la fiche CMS avant toute relance.

Le nom d’utilisateur ou la MAC sert brièvement au calcul d’une empreinte salée en mémoire et d’un suffixe partiel. Les colonnes mot de passe, lien, notes et visionnage sont exclues. Les empreintes restent dans la mémoire de session de l’extension jusqu’à l’effacement ou la fin de la session du navigateur. Le JSON contient les suffixes, les dates, les statuts, les noms de bouquets et, le cas échéant, les opérations et les crédits. Ne pas le publier.

## Tests locaux

Depuis le dossier du panel avec ses dépendances de développement installées, exécuter `node --test tools/cms8k-export/export.test.mjs`. Les tests utilisent des tableaux fictifs sous jsdom. Un essai manuel reste nécessaire pour contrôler le rendu de la version de CMS-8K utilisée.
