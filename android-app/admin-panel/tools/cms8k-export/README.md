# Actualiser le relevé privé Atlas

Cette extension Chrome facultative lit la page affichée après un clic. Elle fonctionne sans clé API, sans navigation automatique, sans appel réseau et sans modification des comptes. Son dossier est séparé du site web Atlas.

## Utilisation

1. Sur un ordinateur de confiance, vérifier les sources. Dans Chrome, ouvrir la gestion des extensions et charger le dossier décompressé `cms8k-export` en mode développeur si son utilisation est autorisée.
2. Dans CMS-8K en anglais, ouvrir la première page de **M3U → Userlist**. Retirer les filtres et la recherche, élargir la fenêtre et garder le même tri. Choisir si possible 100 lignes par page. Après chargement, ouvrir l’extension et cliquer sur **Relever la page active**. Répéter pour chaque page dans l’ordre.
3. Répéter pour **MAG** et **E2**, même si la liste est vide. Comparer les compteurs avec le panel. Conserver le même compte durant tout le relevé. En cas de changement de compte, de journée à Stockholm, de tri ou de total des listes, cliquer sur **Effacer** et recommencer.
4. Pour inclure le journal facultatif, ouvrir **Logs → Subscriptions** sans filtre et trier par date, de la plus récente à la plus ancienne. Relever la première page puis les suivantes dans l’ordre. Le compteur indique le nombre d’opérations relevées, le total affiché et la prochaine position attendue.
5. Saisir éventuellement le solde de crédits juste avant **Exporter pour Atlas**. Importer le fichier JSON dans la rubrique CMS-8K et cliquer sur **Effacer** dans l’extension. Le fichier téléchargé reste sur l’ordinateur. Le protéger ou le supprimer après utilisation.

## Reprendre le journal

- Une page déjà relevée peut être relue. Les opérations aux mêmes positions doivent correspondre. Deux opérations identiques à deux positions distinctes sont conservées.
- Si une page manque, revenir à la position indiquée. Si une page est refusée ou que le stockage est saturé, le dernier relevé enregistré reste disponible.
- Si le total, le tri ou le contenu du journal change, vérifier les listes. **Effacer le journal seul** permet de le reprendre depuis la première page en conservant les trois listes lorsque celles-ci sont toujours à jour.
- **Exporter avec journal partiel** conserve toutes les opérations relevées jusque-là. Pour le jour le plus ancien, le rapprochement avec les lignes reste indéterminé, car la page suivante peut contenir d’autres opérations de ce jour. Une date antérieure à la création de la ligne ou postérieure à la date du relevé, plusieurs lignes portant le même identifiant ou des types différents à la même date rendent aussi le rapprochement incertain.

## Limites et confidentialité

L’import Atlas accepte jusqu’à 10 000 opérations, 20 000 lignes et 3 000 bouquets, dans la limite de 5 000 000 octets au total. Une page qui dépasse le plafond du journal est refusée en entier. Réduire la taille des pages ou exporter le relevé partiel déjà enregistré. Le fichier conserve le format JSON Atlas v1. Le nombre total du journal affiché par le CMS reste dans l’extension. Atlas présente donc toujours l’historique importé comme partiel.

Les pages sont relevées successivement. Une modification à total constant entre deux pages distinctes peut passer inaperçue. Le journal conserve la date affichée, sans heure. Si la page ne signale pas le tri, vérifier manuellement que les opérations les plus récentes viennent en tête. L’extension contrôle l’ordre des jours. Les références L001, L002, etc. correspondent à l’ordre de ce relevé uniquement. Vérifier la fiche CMS avant toute relance.

Le nom d’utilisateur ou la MAC sert brièvement au calcul d’une empreinte salée en mémoire et d’un suffixe partiel. Les colonnes mot de passe, lien, notes et visionnage sont exclues. Les empreintes restent dans la mémoire de session de l’extension jusqu’à l’effacement ou la fin de la session du navigateur. Le JSON contient les suffixes, les dates, les statuts, les noms de bouquets et, le cas échéant, les opérations et les crédits. Ne pas le publier.

## Tests locaux

Depuis le dossier du panel avec ses dépendances de développement installées, exécuter `node --test tools/cms8k-export/export.test.mjs`. Les tests utilisent des tableaux fictifs sous jsdom. Un essai manuel reste nécessaire pour contrôler le rendu de la version de CMS-8K utilisée.
