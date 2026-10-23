# Cinema Viewer V8 — ta salle, tes envies

Version **0.8.0** · application locale + PWA Chrome + extension compagnon · port **18765**.

## Mise à jour depuis V7

1. Ferme l’ancienne fenêtre vidéo détachée et la PWA. Décompresse cette archive.
2. Dans le nouveau dossier, lance **Installer ou mettre a jour.command**. Il installe le programme dans `~/Applications/Cinema Viewer` et redémarre son service local.
3. Dans `chrome://extensions`, recharge **Cinema Viewer**. Le dossier fixe de l’extension est `~/Applications/Cinema Viewer/extension`. Recharge aussi les onglets YouTube ouverts.
4. Rouvre la PWA. Elle doit afficher **V0.8.0** et **Chrome connecté**.

Tu gardes ton historique, tes avis, tes favoris, tes positions de lecture et tes horaires. **Aucun réimport de tes 3 000 vidéos n’est nécessaire.** La base est séparée du programme :

`~/Library/Application Support/Cinema Viewer/cinema_viewer.sqlite3`

La migration sauvegarde une base existante non vide dans le dossier `backups/` avant la première migration V8. Elle annule les anciennes recherches de vidéos encore en attente, mais pas les réparations de métadonnées. Les anciennes vidéos déjà collectées restent dans ta bibliothèque : elles ne sont pas supprimées.

Si le port est occupé par un ancien serveur lancé dans un Terminal, arrête uniquement ce serveur avec Ctrl+C, puis relance l’installateur. Celui-ci ne tue aucun processus inconnu. Les mises à jour suivantes utilisent le même fichier d’installation et le même dossier fixe d’extension ; Chrome exige de recharger l’extension non empaquetée après sa mise à jour.

## 1. Dès l’entrée : « De quoi as-tu envie ? »

Choisis plusieurs catégories, une ou plusieurs envies, et éventuellement un sujet écrit avec tes mots. Par exemple :

> Gaming + Science & tech · Apprendre + Une bonne histoire
> « Les coulisses de la création d’un jeu »

**Préparer ma séance** ouvre une série limitée de recherches YouTube dans les onglets de collecte du Chrome compagnon. **Passer à ma salle** ne lance aucune nouvelle recherche et conserve ta sélection. **Surprends-moi** prépare des pistes variées sans sujet imposé. Le bouton **Ma séance** et **Changer d’envie** rouvrent ce choix à tout moment ; **Relancer la recherche** réutilise les envies affichées.

Les catégories sont combinées avec un **OU** : choisir Gaming et Science permet des vidéos de l’un ou de l’autre domaine. Il ne faut pas que chaque vidéo parle des deux. Maximum : six catégories et trois envies par recherche.

La demande libre est envoyée telle quelle comme première requête. Les catégories et envies produisent des variantes explicites, consultables dans **Les recherches envoyées à YouTube**. Il ne s’agit pas d’un modèle qui comprend toute la vidéo : c’est un moteur local, des métadonnées et des requêtes visibles, sans clé ni API de données YouTube.

## 2. Découvrir, plutôt que parcourir les mêmes chaînes

La V8 ne recherche plus systématiquement les noms d’Ego, Amixem et Astre et ne parcourt pas leurs pages de vidéos. Ces goûts influencent le classement, pas un téléchargement de leur catalogue.

Le plan utilise de **une à six requêtes** thématiques et varie ses pistes aux relances sans texte précis. En découverte libre, il couvre plusieurs univers, avec au plus un thème issu du profil et des thèmes d’exploration tournants. La collecte conserve au plus trois vidéos par chaîne et par requête, quatre par chaîne sur l’ensemble d’une recherche. La sélection finale présente au maximum une vidéo par chaîne nommée, hors espace À garder.

La case **Uniquement des chaînes nouvelles pour moi** exclut les noms de chaînes présents dans ton historique exploitable et tes favoris explicites. L’identification se fait par noms normalisés : ce n’est pas une garantie universelle d’identité des chaînes ou de qualité du contenu.

Les vidéos déjà regardées, marquées Déjà vu, refusées et les exclusions de goûts sont écartées des propositions. **LEGEND** et le filtre de signaux complotistes restent exclus selon tes réglages. Les bandes-annonces restent dans l’espace séparé. Le filtre de contenu utilise titres, descriptions et mots-clés, pas un visionnage sémantique complet ; il peut se tromper. **Autres → Corriger la catégorie** reste disponible.

La catégorie YouTube « Entertainment » alimente maintenant Divertissement. Les classifications locales mises en cache dans d’anciennes versions sont réévaluées à la lecture par le nouveau classifieur, sans supprimer l’historique.

### Trois actions différentes

| Action | Résultat |
|---|---|
| **Mélanger ma réserve** | D’autres vidéos déjà collectées, pour tes filtres et la recherche affichée. Aucun onglet YouTube supplémentaire. |
| **Explorer YouTube** | Une nouvelle collecte pour les envies actuelles. |
| **Surprends-moi** | Une recherche variée, sans texte ni catégorie imposés, en respectant les exclusions et ta durée. |

Quand la réserve est épuisée, la sélection n’est pas réordonnée pour simuler de la nouveauté. L’application propose de chercher ou de **revoir volontairement** les propositions parcourues.

Le suivi distingue les nouvelles entrées dans la bibliothèque, les vidéos retenues pour la recherche et le nombre de chaînes. Une vidéo déjà collectée peut être retenue à nouveau, mais n’est pas comptée comme nouvelle. Le nombre retenu est celui de la collecte avant le tri final de durée, catégorie, date et diversité ; la sélection peut être plus petite.

**Arrêter** annule les tâches encore en attente et garde les résultats déjà reçus. Ces résultats partiels peuvent être affichés immédiatement. La liste finale est issue de la recherche concernée, pas remplie au hasard avec l’ancien stock.

## 3. Le lecteur au bord droit, dans la même salle

La V8 remplace la fenêtre externe par un **volet interne** qui conserve le même lecteur YouTube et la même iframe dans le document local de Cinema Viewer.

- Lance une vidéo avec un clic ou Entrée.
- Clique sur **Bord droit**, ou approche la souris de l’extrême droite de la fenêtre pendant la lecture.
- Approcher le bord droit révèle le volet ; revenir dans la page le replie. Le son continue.
- **Épingler** le maintient ouvert ; **Agrandir** ou **P** revient au grand lecteur.
- La languette **Ma vidéo** permet de l’ouvrir au clic. Le focus clavier dans ses commandes empêche un repli involontaire.

**Le bord détecté est celui de la fenêtre Cinema Viewer**, pas le bord du bureau macOS lorsque tu utilises une autre application. Mets la PWA plein écran pour faire coïncider ces bords. Il n’y a plus de commande d’ouverture de fenêtre externe dans l’application.

Le volet ne reconstruit pas le lecteur et ne change pas son document d’origine. Cela retire le transfert vers une fenêtre vide utilisé en V7. L’erreur YouTube 153 signifie que l’identification du lecteur ou son Referer manque ; cette modification évite cette source de perte d’origine, sans prétendre résoudre tous les blocages YouTube possibles. Ne désactive pas globalement les protections de Chrome. En cas d’échec restant, les commandes Réessayer et Ouvrir dans YouTube sont conservées.

## 4. Tous les avis sont visibles

Sur la proposition principale : **J’aime · Bof · Pas pour moi · Déjà vu · À garder · Autres**. Les boutons sont contrastés et leur état sélectionné est visible. Pas besoin de chercher Déjà vu dans un menu.

Dans le lecteur et le volet : **J’aime · Bof · Pas pour moi · Déjà vu · À garder**. Un avis ne coupe pas la vidéo. Il concerne la vidéo en cours, même si tu explores d’autres propositions derrière le volet. Reclique pour retirer une note ou la mention Déjà vu.

**Pas ce soir** met seulement la proposition de côté jusqu’au lendemain. **Déjà vu** l’écarte des recommandations et l’inscrit dans l’historique, sans fabriquer de position de lecture.

## 5. Reprise, dates, historique, horaires

Les fonctionnalités précédentes restent disponibles :

- **On reprend ?** et l’historique avec positions enregistrées, reprise au clic, retrait d’une carte sans effacer la vidéo.
- Publication exacte quand disponible, relative sinon ; jamais la date d’import utilisée comme publication. **Nouveautés** et filtres 7/30 jours.
- Recherche dans ta bibliothèque, recherche YouTube sur un sujet précis, favoris et films/bandes-annonces séparés.
- Réglages de contraste, taille du texte, animations, sélection au survol et raccourcis ; sous-titres demandés quand disponibles ; minuteur et vitesse.

Dans **Réglages → Chercher à heures fixes**, conserve ou change tes horaires quotidiens. Les recherches programmées réutilisent **la dernière séance confirmée**, y compris ses catégories, envies et sujet. Les recherches ponctuelles du panneau Rechercher ne remplacent pas ces préférences. Le bouton de recherche de l’extension réutilise lui aussi la dernière séance.

Une recherche programmée ou lancée depuis l’extension retrouve sa place dans l’application : **Voir ma nouvelle sélection** est proposé lorsqu’un résultat récent est disponible. La détection se fait au retour dans la salle et périodiquement tant qu’elle est visible. Elle ne remplace pas une lecture en cours. Les résultats plus anciens restent dans la bibliothèque.

**Le serveur local et Chrome avec l’extension doivent fonctionner, avec accès à YouTube.** Une PWA fermée n’empêche pas le compagnon de collecter. Un Mac éteint ou en veille ne fait pas les recherches : le rattrapage éventuel se fait au réveil, sans cumuler toutes les anciennes plages manquées.

## Première installation et développement

Python **3.10 ou plus récent** est requis. L’installateur macOS prépare un environnement virtuel, installe les dépendances et un LaunchAgent local. Il démarre ensuite la salle. Charge le dossier `extension` en mode développeur dans Chrome ; ouvre YouTube une fois pour vérifier connexion et consentement. Installe la page locale comme application depuis le menu Chrome pour la conserver dans le Dock.

Sur Linux ou en développement :

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn server.main:app --host 127.0.0.1 --port 18765
```

L’adresse est `http://127.0.0.1:18765`. Le dossier de données Linux par défaut est `~/.cinema-viewer`. La variable `CINEMA_VIEWER_DATA_DIR` permet un dossier de test isolé. Ne rends pas ce serveur personnel accessible sur Internet.

### Limites et confidentialité

Pas de Data API YouTube, pas de clé de service IA ni d’envoi de l’historique à un fournisseur d’IA. Le profil est local. Les requêtes, métadonnées, miniatures et lectures communiquent naturellement avec YouTube/Google et sont soumises à leurs services. Le collecteur ne contourne ni consentement, ni compte privé, ni restriction d’accès. Les changements de page YouTube peuvent nécessiter une mise à jour de l’extracteur.

Voir **TESTS_V8.md** pour les tests réalisés et leurs limites : la lecture réelle sur ton compte et l’installation macOS ne sont pas validées dans l’environnement de livraison.

### Documentation technique de référence

- YouTube IFrame API : https://developers.google.com/youtube/iframe_api_reference
- Document Picture-in-Picture : https://developer.chrome.com/docs/web-platform/document-picture-in-picture
- Alarmes Chrome : https://developer.chrome.com/docs/extensions/reference/api/alarms

## Validation Publisher — 23 octobre 2026

98 tests Python exécutés avec succès. Captures réelles locales dans docs/captures. Les anciens bilans de livraison décrivent la validation d’origine ; le bilan courant est docs/VALIDATION-PUBLISHER.md.

Code conservé privé en l’absence de licence explicite. Voir SECURITY-REVIEW.md et SECURITY.md.
