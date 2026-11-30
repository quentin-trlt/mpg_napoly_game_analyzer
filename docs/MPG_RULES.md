# Règles MPG

Ce document rassemble les règles de Mon Petit Gazon telles que le dépôt les applique, confrontées à la règle officielle et aux données des trois saisons de la ligue. La référence officielle est l'article de la Ligue 1, [MPG : toutes les règles à connaître](https://ligue1.com/fr/articles/l1_article_443-mpg-toutes-les-regles-a-connaitre-1). Le moteur de match (`mpg/coach/rules.py`) en est la traduction la plus complète. Le test `test_replay_matches_every_played_score` (`tests/test_coach_rules.py`) rejoue chaque match des trois saisons à partir des vraies feuilles de match et retrouve le score exact de tous.

Quand une règle vient des données et non du texte officiel, le document le signale. Les écarts connus entre le moteur et la règle sont regroupés dans une section à part, les points encore incertains à la fin.

Les règles décrites ici sont celles du mode avec remplacements tactiques, le seul utilisé dans la ligue.

## Championnat

Une victoire rapporte 3 points, un nul 1, une défaite 0. Le classement départage les égalités de points par la différence de buts, puis par le nombre de buts marqués (`SORT_KEYS` dans `mpg/standings.py`).

Chaque équipe affronte toutes les autres en aller et retour : 8 équipes et 14 journées en 2024-2025, 10 équipes et 18 journées ensuite. Une journée MPG correspond à une journée de Premier League, avec un décalage constant sur une saison (+7 en 2024-2025, 0 en 2025-2026, +5 en 2026-2027).

## Feuille de match

### Formations

Les formations autorisées sont 3-4-3, 3-5-2, 4-3-3, 4-4-2, 4-5-1, 5-3-2 et 5-4-1 (`FORMATIONS`). Le 4-2-4 n'est possible qu'avec le bonus 424.

Les postes MPG se regroupent en quatre lignes : gardien (G), défenseurs (DC et DL), milieux (MD et MO) et attaquants (A) (`POSTE_GROUPE` dans `mpg/loader.py`). Chaque titulaire occupe une place de sa ligne.

Sur l'export MPG, `ligne_terrain` donne la rangée d'affichage, pas le poste. En 5-3-2, les deux latéraux sont affichés en rangée 2, comme les milieux d'un 3-5-2. Le poste d'une place se déduit donc de la formation, en remplissant G, puis D, M et A de la rangée la plus basse à la plus haute (`slot_lines` dans `mpg/coach/replay.py`).

### Composition

Une feuille de match compte :

- 11 titulaires, chacun à une place de son poste ;
- un banc de 7 joueurs au plus, dont un gardien au plus ;
- un capitaine facultatif, forcément titulaire et joueur de champ, qui ne peut pas être la cible d'un McDo+ ;
- jusqu'à 6 remplacements tactiques, qui ne peuvent pas concerner le gardien ;
- un bonus au plus par match.

Ces contraintes sont vérifiées par `Lineup.validate`.

## Notes

Chaque joueur reçoit la note MPG de son match réel de Premier League, au demi-point près. MPG note tout joueur entré en jeu, même pour une minute. Un joueur qui n'a pas joué en vrai n'a pas de note et doit être remplacé.

Les notes publiées par MPG incluent les bonus. La note brute, utilisée par l'app pour comparer les joueurs, retire les bonus de capitaine, de McDo+, de défense et de Zahia, ainsi que le Suarez et le Cheat Code subis (`lineups_enriched` dans `mpg/facts.py`).

## Remplacements

Les remplacements se font en trois étapes (`_substitute` dans `mpg/coach/rules.py`). Les malus adverses (Suarez, Cheat Code) s'appliquent ensuite, aux joueurs présents sur le terrain à la fin du match.

### 1. Remplacements tactiques

Ils sont examinés dans l'ordre de la feuille. Un remplacement tactique fait entrer le remplaçant à la place du titulaire visé si ce titulaire n'a pas joué ou si sa note est strictement inférieure au seuil choisi. Il faut aussi que :

- le remplaçant ait joué en vrai ;
- il ne soit pas déjà entré ;
- le titulaire visé soit encore sur le terrain.

La note comparée au seuil est celle du titulaire avec les bonus de son équipe (défense, capitaine, McDo+, Zahia), sans les malus adverses. Cette lecture explique les 392 remplacements tactiques examinables des trois saisons : 151 notes sous le seuil, toutes remplacées ; 65 notes égales au seuil et 176 au-dessus, aucune remplacée. Par exemple, de Ligt noté 5 avec +0,5 de défense n'est pas remplacé pour un seuil à 5. La note brute n'explique que 379 de ces décisions.

Le remplaçant entre même si sa note est inférieure à celle du titulaire.

Un Tonton Pat posé par l'adversaire annule tous les remplacements tactiques de l'équipe. Ses remplacements automatiques restent appliqués.

### 2. Remplacements automatiques

Pour chaque place restée vide, MPG prend le premier remplaçant du même poste, dans l'ordre du banc, qui a joué en vrai et n'est pas encore entré. Il garde sa note.

Une fois toutes les places examinées, celles qui restent vides peuvent être prises par un remplaçant d'un poste inférieur, avec un malus d'un point par ligne sautée :

| Place vide | Remplaçant possible | Malus |
|---|---|---|
| Gardien | gardien du banc seulement | — |
| Défenseur | aucun autre poste | — |
| Milieu | défenseur | −1 |
| Attaquant | milieu | −1 |
| Attaquant | défenseur | −2 |

Les données le confirment pour le gardien : sur 40 gardiens titulaires absents, 6 ont été remplacés par le gardien du banc, qui avait joué, et 34 par un Rotaldo, dont 17 alors que des joueurs de champ du banc avaient joué.

### 3. Rotaldo

Une place qu'aucun remplaçant ne peut prendre revient à un Rotaldo, noté 2,5 (`ROTALDO_NOTE`). Un Rotaldo ne marque pas, ni but réel ni but MPG. Il ne reçoit aucun bonus de son équipe, mais subit le Cheat Code adverse, et le Suarez s'il occupe la place du gardien.

## Bonus automatiques

### Bonus défensif

Une formation à 4 défenseurs donne +0,5 à chaque défenseur, une formation à 5 défenseurs +1 (`DEFENCE_BONUS`). Avec 3 défenseurs, pas de bonus. Le bonus ne va qu'aux défenseurs titulaires qui ont joué : ni aux remplaçants entrés à leur place, ni aux Rotaldos.

### Capitaine

Le capitaine reçoit +0,5 (`CAPTAIN_BONUS`) s'il a joué. S'il est absent ou remplacé, le bonus est perdu : il ne passe pas à son remplaçant. Le capitaine se cumule avec tous les bonus, et la règle officielle interdit seulement qu'il soit la cible du McDo+. Dans les 47 matchs où une équipe a posé un McDo+ et désigné un capitaine, ce sont deux joueurs différents, et le capitaine touche bien +0,5 à chaque fois.

Le capitaine et le bonus défensif ne sont pas pris dans la dotation de bonus : le premier se choisit à chaque match, le second dépend de la formation.

## Bonus de la dotation

### Dotation

Chaque équipe reçoit la même dotation en début de saison (`bonus_stock.csv` de chaque saison) :

| Bonus | 2024-2025 | 2025-2026 | 2026-2027 |
|---|---|---|---|
| McDo+ | 3 | 3 | 3 |
| La valise à Nanard | 1 | 1 | 1 |
| Suarez | 1 | 2 | 2 |
| Cheat Code 18-26 | — | 1 | 1 |
| Chapron rouge | 1 | — | — |
| Zahia | 1 | 1 | 1 |
| Miroir | 1 | 1 | 1 |
| 424 | 1 | 1 | 1 |
| Tonton Pat | 1 | 1 | 1 |

Le Chapron rouge a été retiré pour 2025-2026 ([Nouveautés MPG 2025/26](https://ligue1.com/fr/articles/l1_article_2906-)).

Un bonus posé est consommé même s'il n'a eu aucun effet, par exemple quand l'adversaire n'a pas marqué face à une Valise (`remaining_bonuses` dans `mpg/coaching.py`).

### Effets

- **McDo+** : +1 au titulaire de champ choisi, s'il a joué. Il ne peut pas viser le capitaine.
- **Zahia** : +0,5 à chaque titulaire qui a joué, gardien compris. Les remplaçants entrés et les Rotaldos ne le reçoivent pas. Dans les données : 14 gardiens titulaires et 147 titulaires de champ l'ont reçu, aucun des 20 remplaçants entrés ni des 6 Rotaldos.
- **Suarez** : −1 au joueur qui occupe la place de gardien adverse à la fin du match, gardien du banc ou Rotaldo compris. Sur les 25 Suarez appliqués, la cible enregistrée par MPG est toujours cet occupant final ; dans les 3 matchs où le gardien titulaire était absent, c'est le Rotaldo qui a pris −1.
- **Cheat Code 18-26** : −0,5 aux 10 joueurs de champ adverses présents sur le terrain à la fin du match, après les remplacements, remplaçants entrés et Rotaldos compris. Face à un Cheat Code, un Rotaldo est noté 2,0.
- **424** : permet de jouer en 4-2-4, une formation à 4 défenseurs qui donne donc le bonus défensif de +0,5.
- **Tonton Pat** : annule les remplacements tactiques de l'adversaire (voir Remplacements).
- **La valise à Nanard** : annule un but de l'adversaire, réel ou MPG, jamais un CSC. L'adversaire reçoit 5 M€ en compensation (l'effet « +5M » de `bonus.csv`). Le coach ne choisit pas de cible : MPG remplit la cible après le match avec le buteur dont le but est annulé, et la laisse vide si l'adversaire n'a pas marqué. Le but annulé suit cet ordre, observé sur les 15 Valises qui ont annulé un but :
  1. un but MPG dès que l'adversaire en a au moins un (13 cas) ;
  2. sinon un but réel (Matheus Cunha en 2024-2025, Haaland en 2025-2026) ;
  3. jamais un CSC, ni réel ni de Rotaldo.

  Quand l'adversaire a plusieurs buts MPG, c'est celui du joueur placé le plus tôt sur la feuille qui saute, pas celui de la plus petite note (Danso place 3 plutôt que Guéhi place 4 et Saka place 10 ; Diallo place 7 plutôt que Mbeumo place 11 ; Gvardiol place 3 plutôt que Cherki place 6). Cet ordre est observé, il n'est pas écrit dans la règle officielle.
- **Chapron rouge** (2024-2025 seulement) : expulse un joueur de champ tiré au hasard dans les deux équipes, qui peut donc appartenir à l'équipe qui l'a posé. Le joueur expulsé est remplacé par un Rotaldo, à sa place sur le terrain. Sur les 5 posés, il a frappé deux fois l'équipe qui l'avait posé (Doku, Gordon), deux fois l'adversaire (Mitoma, Vardy), et une fois il a été renvoyé par un Miroir (voir ci-dessous). Ce fonctionnement vient des données et de guides non officiels, la règle officielle ne le décrit plus. Le moteur ne le modélise pas : l'effet figure déjà dans les notes du match.
- **Miroir** : retourne le bonus adverse contre l'équipe qui l'a posé, selon le tableau suivant.

### Miroir

| Bonus posé par l'adversaire | Effet du Miroir |
|---|---|
| Aucun | aucun effet |
| Miroir | aucun effet pour les deux équipes |
| 424 | l'adversaire joue en 4-2-4 sans le bonus défensif de +0,5, que le Miroir récupère pour ses propres défenseurs titulaires |
| Tout autre bonus | l'adversaire perd son bonus, dont l'effet profite à l'équipe au Miroir |

Une Zahia renvoyée profite aux titulaires de l'équipe au Miroir, gardien compris. Un McDo+ renvoyé donne +1 au joueur de l'équipe au Miroir qui porte le même numéro, c'est-à-dire la même place sur la feuille, que la cible choisie par l'adversaire, s'il a joué. Le seul Chapron rouge renvoyé a d'abord été tiré sur l'équipe qui l'avait posé (Smith Rowe, place 8) ; après le Miroir, c'est l'équipe au Miroir qui a perdu un joueur (Paquetá, place 6).

Pour la dotation, un bonus renvoyé est compté chez l'équipe qui l'a posé. L'équipe au Miroir ne consomme que son Miroir (`mirrored_bonuses`).

## Score

Le score d'une équipe se calcule ainsi (`score_sheets`) :

> buts réels − arrêt du gardien adverse + buts MPG − but annulé par une Valise adverse + CSC adverses + CSC de Rotaldo adverses

### Buts réels

Chaque but de Premier League marqué par un joueur présent sur le terrain compte : titulaire ou remplaçant entré. Un but marqué par un joueur resté sur le banc ne compte pas.

### Arrêt du gardien

Un gardien noté 8 ou plus (`SAVE_NOTE`), bonus compris, annule un but réel adverse, un seul au plus. Le fichier `goals.csv` marque ce but `bloque`. Les 5 arrêts observés sont tous faits par un gardien à 8 ou plus bonus compris, et aucun gardien à 7,5 n'a bloqué de but (Vicario, Sánchez, Henderson à 7 + 0,5). En J7 de 2026-2027 (Fc ratpi – FC CP), Kelleher, noté 7,5 brut, passe à 8 avec la Zahia et bloque le but d'Ajer.

### Buts MPG

Un joueur de champ peut marquer un but MPG s'il remplit trois conditions : ce n'est pas un Rotaldo, sa note est d'au moins 5 bonus compris (`MPG_GOAL_MIN_NOTE`), et il n'a pas marqué de but réel, même annulé par un arrêt. Il doit alors franchir chaque ligne adverse de son parcours, puis battre le gardien (`mpg_goals`) :

| Poste du joueur | Lignes adverses à franchir, dans l'ordre |
|---|---|
| Défenseur | attaque, milieu, défense |
| Milieu | milieu, défense |
| Attaquant | défense |

Franchir une ligne demande une note strictement supérieure à la note moyenne de cette ligne adverse. Cette moyenne compte les bonus et les Rotaldos. La note du joueur baisse de 1 après la première ligne franchie, puis de 0,5 après chacune des suivantes. Il doit ensuite battre la note du gardien adverse avec cette note réduite. À égalité, l'équipe à domicile gagne le duel, l'équipe à l'extérieur le perd.

Exemple : un milieu à domicile noté 7 face à un milieu adverse à 5,5 de moyenne et une défense à 5,8. Il franchit le milieu (7 > 5,5), passe à 6, franchit la défense (6 > 5,8), passe à 5,5, puis doit battre le gardien : il marque si le gardien a 5,5 ou moins.

### CSC

Un but contre son camp marqué en vrai par un joueur sur le terrain donne un but à l'adversaire.

Les Rotaldos d'une équipe donnent aussi des buts à l'adversaire : un pour 3 Rotaldos, au plus 3 (`rotaldo_own_goals`). De 3 à 5 Rotaldos, c'est un but, de 6 à 8 deux, à partir de 9 trois.

## Écarts du moteur

Aucun écart connu ne reste dans le moteur. Quatre ont été corrigés le 30 novembre 2026 :

- le seuil tactique se compare à la note avec les bonus de l'équipe (`_own_bonus` dans `_substitute`), et non plus à la note brute ;
- la Valise annule d'abord un but MPG, puis un but réel ;
- `Lineup.validate` refuse une feuille où le capitaine est la cible du McDo+ ;
- un McDo+ renvoyé par un Miroir va au joueur de même numéro dans l'équipe au Miroir (`Effects.mcdo_slot`), et non plus au joueur de champ le mieux noté.

## Points à vérifier

- **Suarez qui fait passer un gardien sous 8** : cohérent avec la règle de l'arrêt bonus compris, mais aucun gardien noté 8 brut n'a encore affronté un Suarez.
- **Ordre des buts MPG annulés par la Valise** : observé sur 3 matchs, absent du texte officiel.
- **Chapron rouge** : fonctionnement reconstitué à partir des 5 cas de 2024-2025 et de guides non officiels.

## Sources

- [MPG : toutes les règles à connaître](https://ligue1.com/fr/articles/l1_article_443-mpg-toutes-les-regles-a-connaitre-1), Ligue 1.
- [Nouveautés MPG 2025/26](https://ligue1.com/fr/articles/l1_article_2906-), Ligue 1.
- [Guide des bonus MPG](https://sport-digital.fr/mpg-football-fantasy/), Sport-digital, non officiel.
