# Atlas : carrousel cinéma et DNS
Dans **Contenu affiché → TMDB API** (ou via le raccourci **Accueil**), ajoutez jusqu’à dix visuels horizontaux autorisés sur un serveur HTTPS, choisissez leur ordre, une durée entre 4 et 30 secondes et activez seulement après avoir vérifié l’aperçu. Chaque visuel peut avoir un titre, une ligne de détails et une note facultative. Ce n’est ni une liste ni un lien de lecture. À l’installation rien n’est activé. Si la connexion tombe, l’application conserve le dernier réglage connu ; une image indisponible laisse le fond habituel visible.

Un seul réglage appartient au Worker partagé. Il faut que le panel et les builds TV utilisent le même Worker et la même base. Les builds installés avant l'intégration devront être mis à jour une fois. Le lecteur vidéo, les licences et les mécanismes de distribution ne changent pas.

**DNS / Serveurs** correspond au menu Serveurs existant. Ajouter, renommer, modifier, afficher/masquer et retirer restent disponibles au même endroit et sur la même API. Cette opération n’édite ni DNS Cloudflare ni abonnements. Aucune adresse serveur de client n’est incluse dans le carrousel.

**TMDB** : l’import par identifiant de film ou de série reste désactivé tant que le Worker n’a pas un jeton de lecture (`TMDB_READ_TOKEN`, secret serveur) et `TMDB_COMMERCIAL_ENABLED=true`. N’activer qu’une fois la licence commerciale validée et les crédits officiels ajoutés dans les applications. Voir <https://developer.themoviedb.org/docs/faq>. N’envoyez pas une clé dans le formulaire ni dans GitHub. Les liens HTTPS saisis manuellement doivent également correspondre à des visuels dont vous avez les droits. Les données en mode désactivé restent privées dans le formulaire admin.

## Équivalents dans Atlas
- Serveurs → DNS ; Appareils → utilisateurs et codes appareil ; Activer / Activations → activation et échéance ; Tarifs → réglages existants d’essai selon l’édition.
- Notifications → annonces ; Thème → apparence ; Publicité → écran publicitaire ; Mise à jour → options déjà présentes.
- Format d’identifiant, apparence de la connexion et configuration de distribution : aucun changement dans ce lot. Ne pas confondre un changement cosmétique et une migration d’identifiants ou de droits d’accès.

## Vérification locale
- `cd android-app/admin-panel && npm ci && npm run build && npm test`
- `cd android-app && node --test cloudflare/home_cinema.test.mjs`
- `cd android-app && node cloudflare/worker_security.smoke.mjs`
- Avant tout déploiement, vérifier une édition TV de chaque build avec des images de test autorisées, des bascules ON/OFF et une navigation D-pad pendant la rotation.

## Configuration Atlas : options du panneau de référence
| Option | Où l’utiliser |
| --- | --- |
| DNS Settings | DNS / Serveurs ; création et visibilité via l’outil existant. |
| MAC Users | Appareils ; depuis DNS / Serveurs, lien vers l’activation permettant de choisir une source pour un appareil. |
| Activation Code | Activer une box, code intégral existant. |
| Set Expiration | Activations → Modifier la date, uniquement pour une licence active, datée et pas encore arrivée à terme. Heure locale explicitée, confirmation et rejet d’une édition concurrente. |
| Set Demo | Tarifs → durée d’essai existante. |
| Set Notification | Notifications. |
| Set MAC length | Configuration Atlas → longueur visible dans la liste Appareils du propriétaire. La fiche et les opérations conservent le code complet. |
| App Themes | Thème ; les options dépendent du client et de la plateforme. |
| Login page | Configuration Atlas → titre, texte facultatif et style de l’écran d’activation TV ; désactivé par défaut. L’adaptateur client est inclus ici pour l’entrée Flutter TV qui affiche cet écran. |
| Ads Settings | Publicité. |
| TMDB API | Entrée dédiée Super Admin sous Contenu affiché ; aperçu et ordre conservés. Indicateur de configuration sans affichage du jeton, validation via un import. |
| Remote update | Mise à jour forcée, et liens de livraison par application dans Applications. Aucun canal de distribution ni installation silencieuse ajouté. |
| Configuration | Configuration Atlas, visible uniquement pour le rôle Super Admin. |

L’outil ne change pas la longueur des identifiants stockés : ceux-ci sont des clés du parcours d’activation. Les raccourcis ne créent pas un deuxième système DNS, d’abonnement, de notification ni de distribution. L’API publique d’apparence ne livre que le texte et le style actifs, sans MAC ni réglage privé. Les versions qui n’utilisent pas l’écran d’activation Flutter actuel doivent recevoir leur propre adaptateur avant d’afficher ces réglages.
