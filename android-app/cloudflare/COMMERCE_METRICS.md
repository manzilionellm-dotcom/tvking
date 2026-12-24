# Lecture des indicateurs Atlas

Le tableau de bord et le pilotage conservent leurs routes. Le lot lit les licences et pièces comptables sans modifier les droits, les crédits, les tarifs ou la facturation. La fiche de licence décrit un enregistrement administratif. L'accès effectif à la lecture peut dépendre aussi de l'état de l'appareil, de l'application et d'une éventuelle extension d'essai.

* Pour une licence active, une échéance passée ou égale à l'instant de référence donne le statut expiré. Les autres statuts explicites sont conservés. Une licence d'essai sans échéance reste inactive. Les anciennes dates en secondes sont ramenées en millisecondes.
* `expiring_7d` et `expiring7d` dénombrent les échéances actives des sept prochains jours, essais inclus. La liste et l'export se limitent aux 200 premières. Les deux appels peuvent différer si une échéance tombe entre les instants de mesure.
* Les ventilations par jour, plan et revendeur décrivent les fiches créées sur 30 jours et actuellement hors essai. Leur date de création ne prouve ni renouvellement ni conversion. Les essais désignent ici les licences dont le plan commence par `trial`. Un essai local sans ligne de licence est hors périmètre.
* Les compteurs historiques `paidActive`, `paidExpired` et `newPaid30` nécessitent désormais un paiement enregistré et relié à la licence. Une commande en attente de vérification de l'activation reste hors de ces trois compteurs. Une licence liée à un paiement historique ne démontre pas à elle seule le paiement du dernier renouvellement.
* L'agrégat financier est réservé au rôle `super_admin`. `payments_30d` ventile les montants bruts de `payments` par devise sur les 30 derniers jours. Le champ historique `revenue_30d_cents` reste exprimé en centimes EUR uniquement. Un journal inaccessible entraîne un indicateur indisponible.
* On retient les lignes `succeeded` avec date, montant positif, devise et référence unique de prestataire. Les crédits et les commandes de test sont exclus. Les références en conflit ou manquantes et les dates manquantes ou futures sont signalées, y compris si leur période est indéterminable. Les commandes Atlas Stripe sont rapprochées par référence, identifiant de commande, mode, montant, devise et date. Un encaissement en état `review` exige une vérification d'activation sans perdre le paiement. Le même écart peut compter côté paiement et côté commande. Les deux compteurs ne s'additionnent pas.
* Seuls les enregistrements locaux sont connus. Les virements bancaires, frais, ventes hors Atlas et achats mobiles dépourvus de transaction locale restent à rapprocher auprès du prestataire. Aucun taux de rapprochement externe n'est calculé.

## Vérification et retour arrière

Dans ce dossier, lancer `npm test` et `node api_v1_robustesse.smoke.mjs`. Pour contrôler une copie privée exportée, exécuter `python3 prepare_commerce.py EXPORT_PRIVE DESTINATION_NEUVE`, puis `ATLAS_COMMERCE_ENTRY=/chemin/absolu/vers/DESTINATION_NEUVE/emotiontv-main.js node --test --test-isolation=none commerce_metrics.test.mjs`. Les données sont fictives et le réseau est bloqué dans ce test. Conserver les exports hors de Git.

Le script s'arrête si les points d'intégration diffèrent de ceux examinés. Le dossier produit sert aux tests hors ligne. Pour revenir en arrière, utiliser la copie intacte et annuler le commit de lecture. Aucune migration à inverser.
