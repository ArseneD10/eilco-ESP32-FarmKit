# Plan du projet

## Objectif

Un cerveau sur le Mac, des exécutants autour.

1. La carte envoie, à chaque instant, les mesures, l’état de chaque composant, et une demande d’action.
2. L’API choisit l’action, vérifie qu’elle n’est pas déjà réalisée, puis la renvoie dans le même format : `function` plus `kwargs`.
3. Le même registre sert plus tard à commander certains contrôleurs depuis Telegram ou Slack.
4. La vision et la prévision de nuit restent des capacités du cerveau, plus des décisions codées sur la carte.

Succès du MVP : avec `curl`, on enregistre une mesure et l’état des composants, on obtient soit `noop`, soit un ordre de relais qui change réellement quelque chose, soit une `alert` issue de la caméra du Mac. Un ordre déjà réalisé n’est pas renvoyé. La carte n’a qu’un seul endpoint à connaître.

## Principes

- Une fonction = un nom stable + un dictionnaire d’arguments plats.
- Le serveur exécute les fonctions de décision. La carte exécute les fonctions d’ordre.
- Un message de chat qui vise la carte ne la contacte pas : il entre dans la file, et le prochain cycle le ramène.
- Une seule action dans la réponse. L’Arduino reste simple.
- Chaque `tick` porte l’état réel des composants commandables. Aucune action n’est envoyée si cet état est déjà celui demandé.
- Les routes actuelles (`/vision`, `/weather/...`) restent pendant la migration, puis deviennent des fonctions du registre.

## Schéma

```mermaid
flowchart TB
  subgraph executants [Executants]
    board[Carte Arduino]
    relays[Relais LED alarme]
  end
  subgraph cerveau [Cerveau Mac]
    rpc["POST /rpc"]
    registry[Registre]
    queue[File d ordres]
    camera[Camera locale]
    weather[Accumulateur et Ridge]
    vision[CNN]
  end
  chat[Chat plus tard]
  board -->|"tick, mesures et etats"| rpc
  camera --> vision
  chat -.->|"enqueue, predict_night, status"| rpc
  rpc --> registry
  registry --> weather
  registry --> vision
  registry --> queue
  queue -->|"prochaine action"| rpc
  rpc -->|"set_output ou alert"| board
  board --> relays
```

Priorité quand plusieurs choses sont vraies en même temps :

1. Alerte produite par un modèle sur ce cycle (par exemple animal classé dangereux).
2. Plus vieil ordre déposé par le chat, ou par un appel de test.
3. `noop`, avec dans `kwargs` les infos utiles déjà calculées (prévision de nuit si elle est prête).

Un ordre de file dont le composant est déjà dans l’état demandé est retiré sans être envoyé, puis le cerveau passe à l’ordre suivant dans le même cycle. Une `alert` déjà reflétée par le relais n’est pas renvoyée sur ce cycle ; elle reste valable au cycle suivant si la caméra l’exige encore et que l’état a changé.

## Contrat

### Requête

```json
{
  "function": "tick",
  "kwargs": {
    "temperature_c": 18.2,
    "humidity_pct": 64,
    "components": {
      "alarme": false,
      "pompe": true
    }
  }
}
```

`kwargs` peut être absent ou `{}`. `components` est facultatif : un objet plat, une clé par composant, la valeur est l’état booléen lu par la carte (`true` = actif). Le cerveau conserve la dernière photo reçue et s’en sert pour filtrer `set_output` et `alert`. Un `name` absent de cette photo est refusé : on ne commande pas un composant dont l’état n’a jamais été rapporté.

### Réponse

```json
{
  "status": "ok",
  "function": "set_output",
  "kwargs": { "name": "alarme", "on": true }
}
```

Fonction inconnue ou arguments illisibles :

```json
{
  "status": "error",
  "function": "noop",
  "kwargs": { "detail": "unknown function" }
}
```

La carte applique `function` / `kwargs` seulement quand `status` vaut `ok`.

## Registre visé

Fonctions exécutées sur le Mac :

| Fonction | `kwargs` | Effet |
| --- | --- | --- |
| `ping` | aucun | Répond `pong` |
| `tick` | `temperature_c`, `humidity_pct`, `components`, `observed_at` optionnel | Enregistre mesures et états, met à jour l’accumulateur, renvoie la première action qui change un composant |
| `predict_night` | aucun | Température et humidité moyennes prévues pour la nuit, ou la liste de ce qui manque |
| `status` | aucun | Santé, profondeur d’historique, taille de la file, dernière photo `components` |
| `enqueue` | `function`, `kwargs` de l’ordre carte | Dépose un ordre pour le prochain `tick`. Sert aux tests, puis au chat |

Ordres renvoyés à la carte :

| Fonction | `kwargs` | Effet attendu dans le firmware |
| --- | --- | --- |
| `noop` | infos de lecture seules | Ne rien actionner |
| `set_output` | `name`, `on` | Basculer un relais, une LED ou l’alarme |
| `alert` | `on`, `reason` | Même famille de sorties : le firmware mappe l’alerte sur un relais |

La caméra est branchée au Mac. `classify_image` lit une image locale, ne reçoit rien de la carte, et dépose une `alert` si le label est dangereux. Aujourd’hui l’inférence existe encore comme `POST /vision` (JPEG ou PNG). La correspondance label → action est dans `src/config.py` : `renard` et `voleur` → `danger`, `passant` et `autres` → `ok`.

## Ce qui existe déjà

À réutiliser, pas à réécrire :

- [src/weather/service.py](src/weather/service.py) : historique Open-Meteo au démarrage, mesures carte, prédiction Ridge.
- [src/weather/features.py](src/weather/features.py) : cycle 8h–18h / nuit 19h–7h, fenêtres 7 et 30 jours.
- [src/vision/inference.py](src/vision/inference.py) : CNN, labels triés, device MPS si disponible.
- [src/api.py](src/api.py) : routes actuelles, point d’accroche du futur `POST /rpc`.

Le jeu d’images fait 16 captures d’écran. Les poids vision valident le branchement ; ils ne reconnaissent pas de vrais animaux en conditions réelles.

## MVP

Décisions figées :

- Pas de bot dans le MVP. La file d’ordres se teste au `curl`. Telegram et Slack viendront après, sur le même contrat.
- La caméra est sur le Mac. La carte n’envoie pas d’image. Elle ne fait que recevoir `alert` ou `set_output`.
- La carte commande des sorties tout-ou-rien : relais, LED, alarme. Pas de servo ni de PWM dans cette version.

Inclus :

- `POST /rpc` avec le contrat ci-dessus.
- Fonctions `ping`, `tick`, `predict_night`, `status`, `enqueue`.
- Capture locale : le cerveau classe la dernière image de la caméra du Mac et, si le label est dangereux, le `tick` renvoie `alert` avant tout ordre de la file.
- File d’ordres persistée (SQLite, à côté de `data/weather.db`).
- `tick` enregistre le climat et la photo `components`, puis renvoie une seule action qui modifie réellement un composant : `alert` si la caméra l’exige et que le relais n’y est pas déjà, sinon le premier ordre de file encore utile, sinon `noop`.
- Les routes `/vision` et `/weather/...` continuent de fonctionner.

Hors MVP :

- Bot Telegram ou Slack. Le chat appellera `enqueue` et `predict_night`, sans nouveau protocole.
- Image transportée par la carte.
- Servo, PWM, ou autre chose qu’un état `on` / `off`.
- Suppression des anciennes routes.

Vérification du MVP :

1. `ping` répond `pong`.
2. Trois `tick` avec température et humidité s’accumulent et apparaissent dans `/weather/status`.
3. `enqueue` de `set_output`, puis un `tick` dont `components` montre l’état opposé, renvoie cet ordre une seule fois.
4. Le même ordre, si `components` indique qu’il est déjà fait, disparaît de la file et le `tick` répond `noop`.
5. `predict_night` répond `ok` quand les 11 heures du jour et 30 cycles d’historique sont là, sinon `not_ready` dans `kwargs`.
6. Une image locale classée dangereuse fait renvoyer `alert` au `tick`, avant l’ordre en tête de file. Si le relais d’alarme est déjà dans cet état, le `tick` ne renvoie pas `alert`.

## Après le MVP

1. **Chat.** Un webhook Telegram, puis Slack si besoin, traduit un message en `function` + `kwargs` et appelle le registre. Les ordres carte passent par `enqueue`. Le bot répond avec le JSON d’exécution, en texte court.
2. **Retrait des routes historiques** une fois la carte branchée uniquement sur `/rpc` et la caméra lue en local.
3. **Liste blanche.** Les noms de relais acceptés sont aussi écrits dans la config, en plus de la photo `components` envoyée par la carte.
