---
marp: true
paginate: true
---

# InfraSage

### Un agent IA qui diagnostique les pannes d'applications conteneurisées, avec des probabilités qu'on peut vérifier

Prototype fonctionnel — décembre 2026

---

## Plan

1. La pertinence du problème
2. L'innovation de la solution
3. L'utilisation de l'IA et de l'IA agentique
4. La faisabilité
5. L'impact potentiel

---

# 1. La pertinence du problème

---

## Une panne, c'est d'abord une enquête

- Une application moderne, c'est plusieurs services qui dépendent les uns des autres :
  serveur web, API, base de données, cache, file de messages.
- Quand le site « rame », le symptôme apparaît loin de la cause : le proxy renvoie une
  erreur, mais c'est la base qui est gelée.
- L'ingénieur d'astreinte enchaîne alors des vérifications à la main : journaux,
  conteneurs, réseau, health checks.
- La plus grande partie du temps de résolution passe à **trouver la cause**, pas à la
  réparer.

---

## Pourquoi les outils actuels ne suffisent pas

| Approche | Limite |
| --- | --- |
| Tableaux de bord et alertes | montrent le symptôme, pas la cause |
| Health checks | restent au vert quand un processus est gelé |
| Règles écrites à la main | fragiles, une par panne connue |
| Assistant IA « chatbot » seul | plausible mais invérifiable, peut inventer une cause |

**Le besoin :** un diagnostic rapide, **juste**, qui dit aussi quand il ne sait pas.

---

## Des pannes silencieuses, réellement observées

- **Base de données gelée :** conteneur « running », health check « healthy », mais
  toutes les requêtes bloquent.
- **Mauvais point de terminaison :** tout tourne, mais le worker parle au mauvais Redis.
- **Connexion périmée :** après un redémarrage de MySQL, le backend renvoie des erreurs 500
  alors que chaque conteneur semble sain.

Ces trois cas ont été rencontrés pendant les essais du prototype.

---

# 2. L'innovation de la solution

---

## L'idée : un enquêteur bayésien piloté par un agent

```
Question  ─▶  Agent IA  ─▶  choisit la prochaine action
                  │
                  ▼
        Moteur bayésien ─▶ choisit la sonde la plus informative
                  │            (gain d'information / coût)
                  ▼
        Système réel ─▶ mesure une fois, sans rien modifier
                  │
                  ▼
        P(cause | preuves) mise à jour ─▶ diagnostic, « tout va bien » ou « je ne sais pas »
```

---

## Ce qui est nouveau

1. **Les probabilités ne viennent jamais du LLM.** Le modèle de langage décide quoi faire
   et explique ; un moteur bayésien calibré calcule la confiance.
2. **Le droit de dire « je ne sais pas ».** Sous le seuil de confiance, InfraSage
   s'abstient et nomme ses deux suspects, au lieu d'inventer.
3. **Monde ouvert.** Une observation que rien n'explique rouvre l'hypothèse « cause
   inconnue ».
4. **Vérification dans un jumeau numérique.** Avant de recommander une cause, l'agent
   peut la reproduire dans une copie jetable du système et comparer.
5. **Aucune application en dur.** Donnez un `docker-compose.yml` : InfraSage génère seul
   les sondes et le modèle de pannes.

---

## Comparé aux approches existantes

| | Règles / AIOps classique | Chatbot LLM | **InfraSage** |
| --- | --- | --- | --- |
| Choisit quoi vérifier | non | oui, au hasard | **oui, par gain d'information** |
| Confiance chiffrée | non | non | **oui, calibrée** |
| Peut s'abstenir | non | rarement | **oui, par construction** |
| Agit sur le système réel | parfois | parfois | **jamais (lecture seule)** |
| Nouvelle application | réécrire les règles | prompt | **modèle généré depuis Compose** |

---

# 3. L'utilisation de l'IA et de l'IA agentique

---

## Deux IA complémentaires

**IA probabiliste — le moteur**

- un réseau de causes et de vraisemblances P(résultat | cause) ;
- calibré par apprentissage sur des pannes injectées (estimateur de Dirichlet) ;
- un planificateur qui choisit la sonde maximisant le gain d'information par coût.

**IA agentique — l'enquêteur**

- un LLM avec 15 outils en lecture seule et 1 outil de bac à sable ;
- il décide de l'ordre, critique ses résultats et relance ;
- il rédige une réponse structurée : Verdict, Ce qui s'est passé, Preuves,
  Incertitudes, Prochaine étape.

---

## La boucle agentique

```
1. Preuves rapides   : services, événements récents, journaux
2. Enquête           : run_investigation (le moteur choisit les sondes)
3. Autocritique      : assess_investigation → accept | refine | broaden | abstain
4. Affiner           : reprendre le même postérieur avec les sondes qui séparent
5. Valider (option)  : validate_in_twin, reproduire la cause dans un bac à sable
6. Répondre          : verdict ancré dans les données, jamais dans le texte du LLM
```

**Bornes par message :** 3 tours, 24 sondes, 14 appels d'outils, 1 validation, 120 s
d'enquête.

---

## Des garde-fous contre les erreurs de l'IA

- **Un « tout va bien » se mérite :** il n'est accepté qu'après chaque sonde qui pourrait
  le contredire. C'est ainsi que la base gelée a été trouvée.
- **Pas d'explication par le passé :** les événements antérieurs au démarrage actuel sont
  marqués, et l'agent ne peut pas leur attribuer la panne.
- **Les échecs de mesure ne sont jamais des preuves.**
- **La carte de verdict vient des données,** pas du texte généré.
- **Sans LLM,** un routeur hors ligne garde le diagnostic disponible.

---

## Exemple réel : « Les utilisateurs disent que le blog bloque »

1. L'agent liste les services : les 3 tournent, la base est « healthy ».
2. Première enquête : HEALTHY à 85,8 %, donc pas encore accepté.
3. Autocritique : 5 sondes inutilisées pourraient le contredire, l'agent affine.
4. La sonde « état du processus » de la base renvoie **gelé**.
5. Verdict : **`db_process_frozen`, 99,6 %**, avec l'explication du blocage en cascade.

---

# 4. La faisabilité

---

## Le prototype fonctionne déjà

| Élément | État |
| --- | --- |
| Moteur bayésien, planificateur | terminé |
| Agent adaptatif + console web | terminés |
| Surveillance continue + avis de l'agent | terminée |
| Jumeau numérique (Voting App) | terminé |
| Trois applications diagnostiquées | Voting App, flask-mysql, tout projet Compose |
| Tests automatiques | 1 017 (1 016 réussis, 1 test navigateur exécuté en CI) |

---

## Résultats mesurés

| Expérience | Résultat |
| --- | --- |
| Voting App, modèle calibré | 90/90 hors entraînement, 18/18 en direct |
| flask-mysql, 24 pannes injectées | 24/24 |
| Application inconnue (modèle généré depuis Compose) | 5/5 pannes |
| Faux « tout va bien » en bac à sable | 6 sur 8 évités grâce à l'autocritique |
| Surveillance + agent | incident diagnostiqué et expliqué en 13,4 s |

---

## Un déploiement simple

- **Matériel :** un portable suffit, sans GPU.
- **Prérequis :** Python 3.12 et Docker ; le LLM est optionnel (toute API compatible
  OpenAI ou un CLI local).
- **Une commande** par usage : `start`, `serve`, `watch`, `--app compose start --file …`.
- **Architecture propre :** un cœur en Python pur, la connaissance métier dans des
  fichiers de données, une interface d'adaptateur commune.

---

## Limites assumées

- Le mauvais point de terminaison latent reste parfois classé « HEALTHY » : il faut un
  ajustement combiné du modèle.
- Les modèles générés reposent sur des règles et ne sont pas encore calibrés.
- Les échantillons en direct restent petits (6 à 24 exécutions par campagne).
- Il y a un jeton d'accès partagé et pas encore de comptes par utilisateur.
- Le périmètre est Docker et Docker Compose ; Kubernetes n'est pas encore couvert.

---

# 5. L'impact potentiel

---

## Pour les équipes d'exploitation

- **Moins de temps pour trouver la cause :** l'enquête est automatique, ordonnée par
  l'information.
- **Moins d'erreurs :** une confiance chiffrée et le droit de s'abstenir évitent de
  réparer la mauvaise chose.
- **De meilleures astreintes :** l'incident arrive avec son diagnostic et son explication
  déjà rédigés.
- **Une transmission du savoir :** la connaissance des pannes vit dans un catalogue
  lisible, pas dans la tête d'un expert.

---

## Au-delà du prototype

- **Toute application Compose,** dès aujourd'hui, sans code spécifique.
- **Plus fiable avec le temps :** chaque panne étiquetée améliore la calibration.
- **Une IA de confiance :** une IA explicable et auditable dans un domaine critique, où
  l'humain reste décideur et où rien n'est modifié sans lui.
- **Les étapes suivantes :** Kubernetes, calibration automatique des modèles générés,
  réparation validée en bac à sable (V3), mesure d'énergie.

---

## En résumé

**InfraSage** combine un raisonnement probabiliste calibré et un agent IA autonome pour
diagnostiquer les pannes :

- il choisit lui-même les bonnes vérifications ;
- il chiffre sa confiance et sait dire « je ne sais pas » ;
- il vérifie dans un jumeau numérique avant de conclure ;
- il s'adapte à toute application Docker Compose ;
- il ne touche jamais au système réel.

### Merci — démonstration en direct
