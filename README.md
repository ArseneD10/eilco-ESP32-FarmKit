# Projet électronique

Le Mac est le cerveau. La carte Arduino mesure, demande quoi faire, puis exécute. Un chat Telegram ou Slack pourra donner les mêmes ordres, parce que tout passe par un seul contrat : un nom de fonction et des arguments.

## Auteurs
Ducrocq Arsène (Eilco)
Mohammed Ibrahim Chahed (Eilco)
Boulal Mehdi (Eilco)

## Objectif

Sortir la décision de la carte. À chaque cycle, la carte envoie les mesures des capteurs et l’état réel de chaque composant, puis reçoit l’action à appliquer. Le cerveau compare cet état à l’ordre prévu : si le relais, la LED ou l’alarme est déjà dans l’état demandé, l’action n’est pas renvoyée. Les modèles (image, température et humidité de la nuit) et, plus tard, les messages de chat, ne font qu’alimenter ce même registre.

La carte ne contient pas de règle métier. Ajouter un contrôleur, c’est ajouter une fonction côté serveur et le case correspondant dans le firmware.

## Architecture

```mermaid
flowchart LR
  board[Carte Arduino]
  api[API sur le Mac]
  registry[Registre de fonctions]
  camera[Camera du Mac]
  weather[Meteo]
  queue[File d ordres]
  chat[Telegram ou Slack plus tard]
  board -->|"tick, mesures et etats"| api
  camera -->|"image locale"| api
  api --> registry
  registry --> weather
  registry --> queue
  chat -->|"meme contrat plus tard"| api
  queue --> api
  api -->|"relais ou alerte"| board
```

Un cycle :

```mermaid
sequenceDiagram
  participant Board as Carte
  participant API as Cerveau
  participant Queue as File
  Board->>API: tick avec mesures et etats
  API->>API: memorise l etat de chaque composant
  API->>API: choisit alert ou ordre en file
  alt composant deja dans l etat demande
    API-->>Board: noop
  else label dangereux
    API-->>Board: alert
  else file non vide
    API->>Queue: prochain ordre utile
    API-->>Board: set_output
  else
    API-->>Board: noop
  end
```

Le détail, le MVP et les phases sont dans [PLAN.md](PLAN.md).

## Contrat

Requête et réponse partagent la même forme. `kwargs` est facultatif.

```json
{
  "function": "tick",
  "kwargs": {
    "temperature_c": 18.2,
    "humidity_pct": 64,
    "components": { "alarme": false, "pompe": true }
  }
}
```

`components` est la photo renvoyée par la carte : une valeur booléenne par relais, LED ou alarme. Les mesures restent à côté, au même niveau. Avant de répondre `set_output` ou `alert`, le cerveau relit cette photo. Si le composant visé est déjà dans l’état demandé, l’ordre de file est retiré et la réponse passe à l’action suivante, ou à `noop`. Une alerte modèle déjà réalisée n’est pas renvoyée non plus sur ce cycle ; elle pourra l’être au cycle d’après si l’état a changé.

```json
{ "status": "ok", "function": "noop", "kwargs": {} }
```

`status` est le transport. L’ordre que la carte doit appliquer est uniquement `function` et `kwargs`. Une seule action par réponse : la carte parse un petit JSON. Les ordres suivants restent dans la file jusqu’au prochain cycle.

Les scalaires restent à plat dans `kwargs`. La caméra est sur le Mac : l’image ne passe pas par la carte. Le cerveau la classe sur place et, au prochain `tick`, renvoie une alerte que le firmware applique sur un relais.

## État actuel

La carte parle à `POST /rpc`. Les routes historiques restent disponibles pendant la migration.

| Route | Rôle |
| --- | --- |
| `GET /` | Santé |
| `POST /rpc` | `function` + `kwargs` : `ping`, `tick`, `predict_night`, `status`, `enqueue`, `clear_queue` |
| `POST /vision` | Image JPEG ou PNG, renvoie label et action |
| `POST /weather/reading` | Une mesure de température et d’humidité |
| `GET /weather/predict` | Moyenne de nuit prévue, ou `not_ready` |
| `GET /weather/status` | Heures reçues et profondeur de l’historique |

Une image déposée dans `data/camera/` est classée sur le Mac. Labels `renard` et `voleur` → `danger` (`alert` on) ; `passant` et `autres` → `ok` (`alert` off) sur le relais `alarme` (si l’état carte doit encore changer). Sans image ni modèle, aucune décision vision.

Au démarrage, l’API charge les modèles et amorce l’historique Open-Meteo (archive plus les derniers jours). Les mesures envoyées par la carte ne sont pas écrasées par Open-Meteo.

Lancer le serveur :

```bash
uv run python main.py
```

Interface live (SSE) : ouvrir [http://127.0.0.1:8000/dashboard](http://127.0.0.1:8000/dashboard) — température / humidité du dernier tick, états des composants, dernière action renvoyée à la carte, file d’ordres et journal RPC.

Réexporter les modèles si les poids manquent :

```bash
uv run python scripts/export_vision.py
uv run python scripts/export_weather.py --start 2018-01-01 --end 2025-12-31
```

Les coordonnées par défaut sont Lille (`50.6292`, `3.0573`), dans `src/config.py`.

## Bot Telegram (long polling)

Processus séparé, même cerveau que l’API : il appelle directement [`Brain.handle`](src/brain/service.py) et partage les mêmes fichiers CSV sous `data/` (`orders.csv`, `components.csv`, `telemetry.csv`, `events.csv`, `weather.csv`) avec synchronisation inter-processus par verrou fichier.

Variables d’environnement (chargées automatiquement depuis `.env` si présent) :

- `TELEGRAM_BOT_TOKEN` : jeton depuis [@BotFather](https://t.me/BotFather)
- `TELEGRAM_ALLOWED_CHAT_IDS` : identifiants autorisés, séparés par des virgules (votre user id ou celui d’un groupe)

Ne committez jamais le token. Un fichier `.env` est ignoré par git (voir [.gitignore](.gitignore)).

```bash
export TELEGRAM_BOT_TOKEN="..."
export TELEGRAM_ALLOWED_CHAT_IDS="123456789"
uv run python scripts/run_telegram.py
```

Commandes manuelles, mode auto et supervision disponibles depuis Telegram :

- `/menu` : tableau de bord interactif avec boutons cliquables (pompe, LED, ventilateur, porte, alarme, retour auto, PIR, arrêt d’urgence)
- `/pompe <on|off|auto>`, `/led <on|off|auto>`, `/vent <on|off|auto>`, `/porte <open|close|auto>`, `/alarme <on|off|auto>` : forçage manuel ou retour aux règles automatiques ESP32
- `/auto [composant]` : rend la main aux règles automatiques (un composant ou `all`)
- `/arm`, `/disarm`, `/ack`, `/pir <night|always>`, `/stop` : armement alarme, acquittement, mode PIR, arrêt d’urgence
- `/capteurs`, `/status`, `/report`, `/predict`, `/queue [clear]`, `/csv [orders|components|telemetry|events|weather]` : télémétrie, prévision météo, file d’ordres et export CSV
- Compatibilité conservée : `/help`, `/ping`, `/set <nom> <on|off>`, `/alert <on|off>`
- **Alertes push automatiques** : notification vers `TELEGRAM_ALLOWED_CHAT_IDS` lors des transitions niveau d’eau bas (`< 20 %`), alarme/intrusion (anti-spam `60 s`) et anomalie thermique

## Persistance 100 % CSV (`data/`)

Aucune base SQLite (`.db`) n’est utilisée : toute la persistance serveur repose sur 5 fichiers CSV :

- `data/orders.csv` : file d’attente des ordres RPC (`set_output`, `alert`, `set_mode`, `system`)
- `data/components.csv` : dernier état booléen connu des 5 actionneurs ESP32
- `data/telemetry.csv` : historique des mesures et drapeaux envoyés par `tick` (température, humidité, sol, eau, pluie, lumière, PIR, ultrasons, modes manuels)
- `data/events.csv` : journal d’audit serveur (`enqueue`, `dispatch`, `ack`, `clear_queue`, transitions)
- `data/weather.csv` : historique météo horaire utilisé par la prévision de nuit

## Firmware ESP32 (Keyestudio KS0567)

Le firmware complet pour la carte ESP32 PLUS du kit Keyestudio KS0567 se trouve dans [`firmware/smart_farm/smart_farm.ino`](firmware/smart_farm/smart_farm.ino).


- **Documentation, brochage complet et étalonnage** : [firmware/README.md](firmware/README.md)
- **Plan de validation T01 à T12** : [firmware/docs/TESTS_T01_T12.md](firmware/docs/TESTS_T01_T12.md)
- **Composants exposés dans `components`** : `alarme`, `pompe`, `led`, `ventilateur`, `porte` (compatibles `POST /rpc` `set_output`, `alert`, `set_mode`, `system` et commandes Telegram `/menu`, `/pompe`, `/set`, `/alert`, avec sécurités locales eau `< 20 %`, temporisation pompe `60 s` et repli autonome hors Wi-Fi après `10 s`).
