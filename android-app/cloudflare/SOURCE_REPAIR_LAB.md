# Reprise locale d’une livraison NovaTube sans accusé

Dans `novatube4k-panel.js`, la route panel inscrit chaque livraison avant de répondre. Une coupure après cette écriture laisse un ordre envoyé sans preuve de réception. La route peut présenter le même ordre aux lectures suivantes. Cette chronologie a été reproduite en interrompant le scénario de test avant le premier accusé. Elle ne permet pas de déduire la fréquence réelle des coupures.

## Reproduire sur Node 24, depuis android-app/cloudflare

```sh
node --test --test-isolation=none --test-name-pattern='reprise locale' novatube4k-panel.test.mjs
node --test --test-isolation=none novatube4k-panel.test.mjs
node --test *.test.mjs
```

La variable facultative `NOVATUBE4K_TEST_ENTRY` désigne un point d’entrée local de confiance pour rejouer uniquement les six scénarios de reprise avec un autre contrat API. Le banc utilise les routes authentifiées et le stockage SQLite en mémoire de la fixture. Les appels réseau extérieurs font échouer le test. Le stockage des objets durables est simulé en mémoire.

## Limites du moteur d’essai

- `sourceRepair` vit exclusivement dans `test_support`. Aucun import dans le Worker, aucune tâche planifiée, aucun signal réseau. Le module refuse D1, les bases sur disque et les bases attachées.
- Par défaut, `preview` évalue la situation en lecture seule. `simulate` produit une instruction locale de relecture de l’état courant. Elle réutilise la référence d’ordre et la révision, sans recopier de liste ni créer d’ordre. Le banc peut la consommer via la route de la fixture. Il n’existe aucun mode connecté.
- Le moteur exige une unique livraison de type source dont l’appareil, le client, le droit d’accès et la révision publiée concordent. Toute suppression, restauration, opération de licence ou révision remplacée est exclue.
- Les délais de laboratoire sont 15 secondes après la dernière livraison et 45 secondes entre essais, avec deux tentatives au plus. Une nouvelle livraison repousse l’échéance. Le délai de validité de l’ordre reste prioritaire. L’examen manuel prend le relais quand le budget est épuisé.
- Toute réception ou lecture de l’état bloque les relances. Seule la concordance des accusés de la commande et de sa révision permet de constater `config_saved`. Cette preuve ne mesure ni la lecture vidéo ni la disponibilité des flux. Avec le contrat récent, une erreur d’import non terminale peut laisser la commande envoyée et la révision servie.
- `cancel` arrête la simulation. Les fins de tentative libèrent le suivi temporaire. Le journal conserve l’état observé, la révision, l’heure, l’essai précédent et la décision. Une panne du journal annule la mutation locale et interdit de retourner une instruction. Les lignes métier sont comparées avant et après le scénario de relance.
- La fermeture de SQLite efface le journal et le budget. La reprise après redémarrage, la concurrence distribuée, les délais de transport et les appareils physiques restent à tester avant toute intégration. Le retrait du banc est sans effet sur la production.
