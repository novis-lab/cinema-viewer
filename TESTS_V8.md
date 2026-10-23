# Vérifications — Cinema Viewer 0.8.0

## Exécuté dans l’environnement de livraison

**98 tests Python réussis** (`python -m pytest -q`). Les régressions V5–V7 sont conservées ; leurs attentes de version, recherches par noms de chaînes, limite de deux vidéos par chaîne et état de séance simple ont été actualisées lorsque V8 change explicitement le comportement.

Couverture principale : nettoyage des titres, métadonnées/date, exclusions de goûts, historique importé, progression réelle vs position, reprise, annulation d’avis, source des bandes-annonces, validation de paramètres et origines locales, snapshot 3 000 entrées, migration sans perte, classement, catégories multiples avec OU, diversité, nouvelles chaînes, compteurs de vrais ajouts, déduplication, provenance des résultats, rotation des recherches, horaires et récupération des résultats d’une tâche de fond.

**28 vérifications JavaScript réussies** : 7 extractions de base, 7 tests d’horaires, 8 extractions/dates/tri, 6 nouveaux tests de collecte diverse et d’exclusion des étagères publicitaires ou de suggestions. La commande `node --test tests/*.cjs` regroupe deux fichiers en sous-tests, d’où un total TAP de 15 entrées plutôt que 28.

Contrôle de syntaxe Node de tous les fichiers JavaScript web/extension ; compilation Python ; vérification syntaxique Bash des `.command` et scripts shell. Tous les assets de la page et du cache PWA sont aussi vérifiés par l’API de test.

## 15 parcours d’interface réussis

Exécution de `CV_TEST_OUTPUT=/mnt/data python tests/browser_v8.py` dans Chromium sans interface visible. Le test regroupe plusieurs assertions par parcours :

1. Entrée facultative, dates, reprises, cinq avis principaux visibles, aucune iframe au repos.
2. Survol et flèches silencieux ; Entrée déclenche uniquement la lecture explicite.
3. J’aime/Bof/Pas pour moi/Déjà vu/retrait d’avis/favori sur le même lecteur actif.
4. Bord droit depuis le grand lecteur, repli, réouverture, focus clavier, même iframe et même document, aucune seconde fenêtre.
5. Plein écran de l’application avec avis, fermeture et sauvegarde de position.
6. Restauration de l’état de séance et reprise après recréation de la page de test.
7. Déjà vu sur le tableau principal : retrait de la proposition et historique sans fausse progression.
8. Catégories multiples, envies et texte libre : vraie file serveur, requêtes visibles, aucune lecture déclenchée.
9. Avancement après réception de lots : résultats propres à la recherche, une proposition par chaîne.
10. Mélange sans répétition, puis épuisement explicite sans pseudo-mélange ni tâche supplémentaire.
11. Relance pendant la lecture : la sélection est changée seulement sur demande, la vidéo reste la même.
12. Résultats d’une recherche lancée hors de l’interface : bouton pour les retrouver sans remplacement automatique.
13. Arrêt de recherche : tâches restantes annulées, propositions partielles utilisables.
14. Largeurs 1 440, 1 024, 768 et 390 px : absence de débordement horizontal, boutons visibles, dialogue utilisable, lecteur principal d’au moins 200 × 200 px.
15. Aucune exception JavaScript applicative non interceptée dans ces parcours.

### Ce qui est réel et ce qui est simulé

**Réels :** DOM et CSS livrés, scripts d’interface, API FastAPI, SQLite, fonctions de classement, file de tâches, enregistrements d’avis/progression/état, requêtes et réponses HTTP du serveur de test isolé.

**Simulés :** SDK et flux vidéo YouTube, miniatures, lots de résultats renvoyés par le compagnon, Storage du navigateur dans le banc d’essai.

Le Chromium administré de cet environnement bloque la navigation HTTP/HTTPS par politique (`ERR_BLOCKED_BY_ADMINISTRATOR`). Le test charge donc le HTML/CSS/scripts dans un document `about:blank` et utilise un pont vers le vrai serveur local. **Ce montage est limité aux tests, pas présent dans l’application livrée.** L’application réelle sert sa page depuis localhost et conserve son lecteur dans cette page. Le code d’origine et de Referrer, ainsi que l’en-tête HTTP, sont vérifiés séparément ; la transmission réelle du Referer à YouTube n’est pas testée de bout en bout.

Un avertissement de fermeture du pont Playwright (`TargetClosedError`) peut apparaître après les parcours lors de la destruction d’une page avec des requêtes encore en vol. Il appartient au banc de test et ne constitue pas une exception relevée dans l’interface. Les dépréciations `on_event` FastAPI et d’un ancien argument httpx apparaissent également dans les tests Python ; elles ne les font pas échouer.

### Non validé dans cet environnement

Installation native macOS/LaunchAgent, véritable installation PWA dans le Dock, extension connectée à ton Chrome et à ton compte YouTube, rendu et lecture réseau YouTube réels, disponibilité/pertinence des résultats actuels de ton compte, comportement après les prochains changements de DOM YouTube. La disparition universelle de l’erreur YouTube 153 n’est pas garantie : la V8 retire le transfert de lecteur vers une fenêtre externe, une source plausible de perte de contexte, sans modifier les protections de Chrome.

Le rapport de parcours est fourni dans `tests/browser_v8_report.json`. Les fixtures sont synthétiques ; aucun historique personnel ni base préremplie n’est livré.

## Relancer les tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
node --test tests/*.cjs
# Chromium requis pour le banc d’interface :
CHROMIUM_PATH=/chemin/vers/chromium CV_TEST_OUTPUT=/tmp python tests/browser_v8.py
```

Le test d’interface crée une base temporaire et un port libre : il n’utilise pas ta base quotidienne.
