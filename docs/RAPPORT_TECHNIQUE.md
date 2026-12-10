# InfraSage — rapport technique

État au 10 décembre 2026, branche `feat/adaptive-hardening`. Ce rapport décrit le
prototype tel qu'il fonctionne aujourd'hui, avec les résultats mesurés et ses limites.

## 1. En une phrase

InfraSage diagnostique une panne dans une application conteneurisée en choisissant les
vérifications les plus utiles, en les exécutant sur le système réel, et en mettant à jour
la probabilité de chaque cause possible jusqu'à être assez sûr ou à reconnaître qu'il ne
sait pas. Un agent IA pilote l'enquête et l'explique en langage clair. Les probabilités
viennent toujours d'un moteur bayésien, jamais du modèle de langage.

## 2. État du prototype

Le prototype est complet de bout en bout : chaque partie fonctionne et a été mesurée en
conditions réelles.

| Élément | État |
| --- | --- |
| Moteur bayésien et planificateur | Terminé, indépendant de toute application |
| Trois applications diagnostiquées | Voting App (calibrée), nginx-flask-mysql, tout projet Docker Compose |
| Agent IA adaptatif | Terminé : enquête, critique, affine, élargit, valide dans un bac à sable |
| Console web | Terminée : chat, trace des étapes, incidents, connexion optionnelle |
| Surveillance continue | Terminée, en lecture seule, avec réponse de l'agent pour chaque incident |
| Jumeau numérique | Terminé pour la Voting App |
| Tests automatiques | 1 017 tests : 1 016 réussis ; le test navigateur est ignoré ici faute de Selenium et la CI l'exécute |

Ce qui reste relève de la qualité des modèles et de la mise en production, pas de
fonctionnalités manquantes (voir section 12).

## 3. Architecture

```
            ┌─────────────────────────────── Console web (FastAPI + JS sans build) ──┐
Opérateur ─▶│  chat, trace des étapes, verdict, incidents, connexion par jeton       │
            └──────────────┬─────────────────────────────────────────────────────────┘
                           │
                 ┌─────────▼─────────┐      ┌───────────────────────────────┐
                 │  Agent IA (LLM)   │─────▶│ 15 outils en lecture seule    │
                 │  boucle bornée    │      │ + 1 outil bac à sable (option) │
                 └─────────┬─────────┘      └──────┬──────────────┬─────────┘
                           │                       │              │
                ┌──────────▼──────────┐   ┌────────▼──────┐  ┌────▼──────────────┐
                │ Core V1 (Python pur)│   │ Adaptateur    │  │ Jumeau numérique  │
                │ orchestrateur,      │◀─▶│ d'application │  │ copies jetables   │
                │ planificateur,      │   │ (sondes)      │  │ infrasage-sbx-*   │
                │ moteur bayésien     │   └────────┬──────┘  └───────────────────┘
                └──────────▲──────────┘            │
                           │              ┌────────▼────────┐
                 Catalogue (données) :    │ Docker : conteneurs, réseaux,
                 hypothèses, tests,       │ HTTP, TCP, /proc, santé
                 vraisemblances           └─────────────────┘
```

Quatre règles structurent le code :

1. **Le cœur est pur.** `backend/core/` ne connaît ni Docker ni aucune application. Une
   recherche automatique le vérifie à chaque contrôle.
2. **La connaissance métier est une donnée.** Hypothèses, tests et probabilités vivent
   dans un catalogue YAML/JSON, validé par un chargeur commun.
3. **Les noms d'application viennent d'un seul descripteur.** Outils, agent, console et
   routes ne contiennent aucun nom d'application ; un test échoue si quelqu'un en ajoute un.
4. **Rien ne modifie le système réel.** Les sondes mesurent sans rien changer ; les
   injections de pannes ne visent que des copies jetables ou des projets lancés par
   InfraSage, et seulement sur demande explicite.

## 4. Le moteur de diagnostic

### 4.1 Le catalogue

Pour une application, le catalogue décrit :

- **des hypothèses** : les causes possibles, par exemple « Redis arrêté », « worker
  gelé », « mauvais point de terminaison », plus `no_fault` (tout va bien) et
  `other_unknown` (une cause hors catalogue) ;
- **des tests** : les vérifications possibles, chacune avec ses résultats possibles (par
  exemple `connected`, `refused`, `timeout`) et un coût estimé ;
- **des vraisemblances** : pour chaque test et chaque hypothèse, la probabilité de chaque
  résultat, P(résultat | cause).

Le catalogue de la Voting App contient 16 hypothèses et 23 tests, dont 19 sont exécutés
sur le système réel.

### 4.2 La boucle d'enquête

```
répéter
    1. pour chaque test éligible, calculer le gain d'information attendu / coût
    2. exécuter le meilleur test une fois, sur le vrai système
    3. si la mesure a échoué : l'écarter (elle ne compte jamais comme preuve)
       sinon : P(cause | résultat) ∝ P(résultat | cause) × P(cause)
    4. arrêter si une cause dépasse le seuil de confiance (0,80 par défaut),
       si le budget est épuisé, ou si plus aucun test n'apporte d'information
fin
verdict : DIAGNOSED (une cause), HEALTHY (no_fault en tête) ou ABSTAIN (pas assez sûr)
```

Le **gain d'information** est la baisse attendue de l'entropie de la distribution des
causes. Le planificateur choisit donc le test qui sépare le mieux les suspects restants,
au meilleur coût.

Quatre garde-fous rendent le résultat honnête :

- **Monde ouvert :** si un résultat est improbable sous toutes les causes connues,
  `other_unknown` est rouvert à sa probabilité initiale, au lieu de forcer une cause
  connue.
- **Abstention :** sous le seuil, le verdict est « je ne sais pas » avec les deux
  premiers suspects, plutôt qu'un diagnostic faux.
- **Échecs exclus :** une sonde qui n'a pas pu mesurer (délai Docker, image sans outil)
  est rapportée comme non disponible et n'entre jamais dans le calcul.
- **Groupes de preuves :** deux tests qui mesurent la même chose ne comptent qu'une fois.

### 4.3 Calibration

Les vraisemblances de départ sont des estimations d'ingénieur. Pour la Voting App, elles
ont été ajustées sur 90 pannes injectées (estimateur de Dirichlet, `alpha = 0,1`, force du
prior 5). Le modèle calibré obtient 90 sur 90 sur des exécutions tenues à l'écart et 18 sur
18 en direct. L'estimateur garde toujours les exécutions d'évaluation hors de
l'entraînement.

## 5. Les sondes

Une sonde mesure une seule chose, une seule fois, sans rien modifier. Un kit commun
(`lab/apps/probekit.py`) couvre ce dont la plupart des applications ont besoin :

| Sonde | Ce qu'elle mesure |
| --- | --- |
| État d'exécution | le conteneur tourne, s'est arrêté, redémarre |
| État du processus | le PID 1 est-il gelé (lu dans `/proc/1/status`) |
| Santé | le résultat du health check déclaré |
| HTTP | une requête sur le port local publié : `ok`, `server_error`, `timeout` |
| Attachement réseau | le conteneur est-il encore sur son réseau |
| TCP | une connexion depuis l'espace réseau du service appelant, par un petit conteneur auxiliaire épinglé |

La Voting App ajoute 13 sondes spécialisées : PING Redis canonique, `pg_isready`,
signature des journaux du worker, pression CPU, mémoire et disque de l'hôte, etc.

## 6. Les applications

Un registre (`lab/apps/registry.py`) nomme les applications ; `INFRASAGE_APP` ou
`./infrasage.sh --app NOM` choisit l'application active. Chaque application fournit le même
contrat (`LabApp`) : un descripteur, un catalogue, une vue du laboratoire vérifiée par
propriété, `investigate(...)` et `probe(nom)`.

| Application | Origine | Modèle | Pannes injectables |
| --- | --- | --- | --- |
| Voting App (Docker) | 5 services, application de démonstration | 16 hypothèses, 23 tests, calibré sur 90 exécutions | 15 scénarios |
| nginx-flask-mysql | exemple officiel docker/awesome-compose, non modifié | 7 hypothèses, 9 tests, estimations validées sur 24 exécutions | 5 |
| Tout projet Compose | n'importe quel `docker-compose.yml` | généré automatiquement | arrêt, gel, déconnexion réseau |

### L'adaptateur Compose générique

C'est l'élément qui rend InfraSage applicable à d'autres systèmes sans code spécifique :

1. `./infrasage.sh --app compose start --file docker-compose.yml` lance le projet sous le
   nom `infrasage-c-<nom>`, ports publiés uniquement sur l'interface locale, avec une
   étiquette de propriété. `adopt` s'attache en lecture seule à un projet existant.
2. InfraSage lit la configuration : services, `depends_on`, réseaux, health checks. Il
   mesure quels ports parlent HTTP et sur quel port chaque service écoute.
3. Il génère le descripteur, les sondes et un catalogue. Par service, il crée les
   hypothèses « arrêté » et « gelé », et « malade » si un health check est déclaré. Par
   service et réseau sur un chemin de dépendance, il crée « déconnecté ».
4. Les vraisemblances viennent de règles de propagation écrites : par exemple, un service
   arrêté fait échouer le HTTP de ceux qui en dépendent, et les connexions TCP vers lui
   sont refusées.

Testé sur le fichier Compose de flask-mysql, sans rien écrire à la main : le modèle
généré (11 hypothèses, 15 sondes) a trouvé les 5 pannes injectées quand toutes les sondes
tournent (confiance de 99,5 % à 99,99 %).

## 7. L'agent IA

### 7.1 Rôle

L'agent reçoit la question de l'opérateur (« le blog est lent, pourquoi ? ») et tous les
outils. Il décide lui-même de l'ordre des actions. Il ne calcule jamais de probabilité :
il lit celles du moteur et décide de la suite.

### 7.2 La boucle adaptative

```
question ─▶ preuves rapides (services, événements, journaux)
         ─▶ run_investigation         (le moteur choisit et exécute les sondes)
         ─▶ assess_investigation      (critique à base de règles)
               ├─ accept    : la cause est sûre, ou HEALTHY après contre-vérification
               ├─ refine    : relancer en reprenant le postérieur, avec les sondes qui séparent
               ├─ broaden   : chercher des preuves hors catalogue (journaux, config, réseau)
               └─ abstain   : dire clairement ce qui reste incertain
         ─▶ validate_in_twin (option) : reproduire la cause dans un bac à sable
         ─▶ réponse : Verdict, Ce qui s'est passé, Preuves, Incertitudes, Prochaine étape
```

Points importants :

- **Reprise exacte.** Un tour repris continue sur le postérieur stocké. Une sonde déjà
  consommée ne compte jamais deux fois. Reprendre donne exactement le même résultat qu'une
  seule enquête sur les mêmes preuves.
- **Contre-vérification d'un HEALTHY.** Un « tout va bien » n'est accepté qu'après
  l'exécution de chaque sonde inutilisée qui pourrait le contredire. C'est ce qui attrape
  les pannes silencieuses (processus gelé, health check au vert).
- **Ancrage dans le présent.** Les événements antérieurs au démarrage actuel d'un
  conteneur sont marqués, et l'agent a l'interdiction de leur attribuer la panne présente.
- **Budget borné par message :** 3 tours, 24 sondes, 1 validation, 14 appels d'outils,
  120 s d'enquête et 900 s au total.

### 7.3 Les outils

| Couche | Outils | Effet sur le calcul |
| --- | --- | --- |
| Preuves | `list_services`, `inspect_service`, `get_logs`, `get_recent_events`, `test_connectivity`, `explain_path`, `get_config_diff` | aucun : des faits bornés et masqués, pour expliquer |
| Inférence | `run_probe`, `run_investigation`, `get_investigation`, `assess_investigation`, `explain_hypothesis`, `compare_hypotheses`, `list_incidents`, `get_incident` | passe par le moteur bayésien |
| Bac à sable (option) | `validate_in_twin` | aucun : un rapport étiqueté, jamais une preuve |

Les secrets sont masqués et les variables d'environnement ne sortent jamais. Une seule
action en direct tourne à la fois.

### 7.4 Fournisseurs de modèle

L'agent accepte toute API compatible OpenAI (DeepSeek par défaut) ou le CLI Codex local.
Sans modèle, un routeur par mots-clés hors ligne prend le relais : le diagnostic reste
disponible, seule l'explication est plus simple.

## 8. Le jumeau numérique

Le bac à sable copie le laboratoire réel (mêmes images, commandes, health checks et rôles
réseau) dans un projet jetable `infrasage-sbx-<id>`.

Il sert à trois choses :

- **Calibration :** produire des pannes étiquetées pour ajuster les vraisemblances.
- **Confirmation :** quand le moteur hésite entre deux causes, reproduire chacune et
  comparer les motifs de sondes.
- **Validation par l'agent :** confirmer une cause avant de la recommander. Mesuré en
  direct : « Redis arrêté » confirmé en 55,6 s.

L'étiquette de la panne n'est écrite qu'après le gel du diagnostic, et aucun module de
diagnostic n'importe le jumeau ; un test l'impose.

## 9. Console et surveillance

**Console web** (`./infrasage.sh serve`, http://127.0.0.1:8000) :

- chat avec l'agent, trace de chaque étape en direct et carte de verdict construite à
  partir des données ;
- onglet Incidents, palette de commandes (Ctrl+K) et rapport Markdown exportable ;
- connexion optionnelle par jeton (`INFRASAGE_CONSOLE_TOKEN`) et conversations gardées
  sur le serveur, par application.

**Surveillance** (`./infrasage.sh watch [--agent]`) :

- écoute les événements Docker des conteneurs possédés, avec un sondage de secours ;
- lance une enquête à chaque anomalie et enregistre l'incident ;
- avec `--agent`, demande en plus l'avis de l'agent et le stocke avec l'incident.

Elle ne redémarre, ne répare et n'injecte jamais rien.

## 10. Sécurité

- Lecture seule partout sur le système réel ; aucune réparation automatique.
- Propriété vérifiée par manifeste et étiquettes avant toute opération qui change un état.
- L'injecteur refuse, avant tout appel Docker, tout projet qui n'est pas le laboratoire
  jumeau ou un bac à sable.
- Injections uniquement avec `--allow-fault-injection` explicite.
- Les ports publiés sont uniquement sur l'interface locale, les secrets sont masqués et
  le cookie de session est HttpOnly.

## 11. Résultats mesurés

| Expérience | Résultat |
| --- | --- |
| Voting App, modèle calibré | 90/90 sur exécutions tenues à l'écart, 18/18 en direct |
| flask-mysql, 24 pannes injectées (toutes sondes) | 24/24 correctes |
| Adaptateur Compose générique, 5 pannes (toutes sondes) | 5/5 correctes (99,5 % – 99,99 %) |
| Même adaptateur, enquête courte | 4/5 ; la 5e (base gelée) attrapée par la contre-vérification de l'agent (97,9 %) |
| Campagne de 24 exécutions en bac à sable, avec la contre-vérification | 6 des 8 faux « HEALTHY » deviennent « cause non confirmée » ; aucun verdict correct changé |
| Chat en direct, flask-mysql, base gelée | trouvée : `db_process_frozen` à 99,6 % |
| Surveillance + agent, base arrêtée | incident « db arrêtée », réponse de l'agent en 13,4 s |

## 12. Limites connues

- **Mauvais point de terminaison latent (Voting App).** La sonde le voit, mais le modèle
  conclut encore parfois « HEALTHY ». L'ajustement spécifique a supprimé les faux verdicts
  mais dégradé les autres pannes ; il faut un ajustement combiné (90 exécutions d'origine
  + nouvelles exécutions).
- **Modèles générés non calibrés.** L'adaptateur Compose utilise des règles ; une
  commande de calibration comme celle de flask-mysql reste à ajouter.
- **Petits échantillons en direct.** Les campagnes comptent de 6 à 24 exécutions.
- **Un jeton partagé**, pas de comptes par utilisateur ; une application par processus
  serveur.
- **Le jumeau numérique** n'existe que pour la Voting App.
- **Hors périmètre volontaire :** graphe de topologie, interface React, mesure
  d'énergie (V3).

## 13. Démarrer

```sh
./infrasage.sh setup                              # dépendances et sonde TCP auxiliaire
./infrasage.sh start                              # Voting App + une enquête (JSON)
./infrasage.sh serve                              # console sur http://127.0.0.1:8000
./infrasage.sh --app flask-mysql start            # deuxième application
./infrasage.sh --app compose start --file docker-compose.yml --name shop
./infrasage.sh --app compose serve                # console sur ce projet
./infrasage.sh watch --agent                      # surveillance continue
```

Pour l'agent, définir `INFRASAGE_LLM_API_KEY` (et éventuellement `INFRASAGE_LLM_BASE_URL`
et `INFRASAGE_LLM_MODEL`) dans `.env`.

## 14. Repères dans le code

| Dossier | Contenu |
| --- | --- |
| `backend/core/` | modèles, orchestrateur (Python pur) |
| `backend/diagnosis/` | moteur bayésien, chargeur et catalogues, estimateur |
| `backend/optimization/` | planificateur (gain d'information / coût) |
| `backend/tools/`, `backend/agent/` | outils de l'agent, boucle de l'agent |
| `backend/api/` | API FastAPI et console |
| `backend/daemon/` | surveillance |
| `backend/twin/` | jumeau numérique, injecteur, campagnes |
| `lab/apps/` | registre, kit de sondes, applications (Voting App, flask-mysql, Compose) |

Le dépôt compte environ 25 000 lignes de Python et 1 017 tests.
