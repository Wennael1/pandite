# Relier PANDITE à Claude avec MCP

Le serveur MCP `pandite` utilise le SDK Python officiel et communique avec Claude en stdio. Il transmet ses requêtes à une instance PANDITE déjà démarrée. Les recherches passent par l’API habituelle et alimentent son historique et son journal d’audit.

**Usage légal** limité à soi-même, à une personne consentante ou à un CTF.

**Données personnelles (RGPD).** Les valeurs transmises par l’assistant et les résultats qu’il lit sont envoyés à son fournisseur, même lorsque PANDITE tourne en local. Vérifiez que vous êtes autorisé à les lui communiquer.

## Installation et variables

Placez-vous à la racine du dépôt PANDITE, puis créez un environnement Python dédié au serveur MCP (son dossier peut être n’importe où, ici `~/.venvs/pandite-mcp`) et installez-y les dépendances. [Démarrage de PANDITE](../README.md#installation) · [SDK Python officiel](https://github.com/modelcontextprotocol/python-sdk/tree/v1.26.0).

```sh
python3 -m venv ~/.venvs/pandite-mcp
~/.venvs/pandite-mcp/bin/python -m pip install -r requirements.txt
```

Sous Windows, le chemin de l’interpréteur se termine par `pandite-mcp\Scripts\python.exe`.

| Variable | Rôle |
| --- | --- |
| `PANDITE_URL` | Adresse de PANDITE. Par défaut `http://127.0.0.1:8765`. Utilisez HTTPS sur le réseau si un mot de passe est transmis. |
| `PANDITE_PASSWORD` | Mot de passe de l’instance, si elle en exige un. Conservez-le dans votre configuration locale privée. |
| `PANDITE_MCP_ACCEPT_TERMS` | Définissez-la à `1` uniquement après lecture et acceptation personnelles des conditions sur `/mentions-legales` de votre instance. Sans cette valeur, les outils demandent votre accord. |

Le serveur MCP ouvre sa propre session HTTP au premier appel autorisé et réutilise ses cookies pendant la durée du processus.

## Claude Code

Depuis la racine du dépôt, après avoir accepté les conditions, enregistrez le serveur en remplaçant le chemin Python par son chemin absolu. Retirez la ligne du mot de passe si l’instance est sans protection par mot de passe. Ouvrez ensuite Claude Code depuis ce dépôt et vérifiez la connexion avec `/mcp`. [Documentation Claude Code](https://code.claude.com/docs/en/mcp).

```sh
claude mcp add --scope local \
  --env PANDITE_URL=http://127.0.0.1:8765 \
  --env PANDITE_PASSWORD='<mot-de-passe>' \
  --env PANDITE_MCP_ACCEPT_TERMS=1 \
  --transport stdio pandite -- /chemin/vers/pandite-mcp/bin/python -m app.mcp_server
```

## Codex

Codex (connecté avec votre compte ChatGPT) accepte aussi les serveurs MCP en stdio. Même principe que pour Claude Code : chemin absolu de l’interpréteur, et `PYTHONPATH` vers le dépôt si vous lancez Codex depuis un autre dossier. Vérifiez ensuite avec `codex mcp list`.

```sh
codex mcp add pandite \
  --env PYTHONPATH=/chemin/vers/pandite \
  --env PANDITE_URL=http://127.0.0.1:8765 \
  --env PANDITE_PASSWORD='<mot-de-passe>' \
  --env PANDITE_MCP_ACCEPT_TERMS=1 \
  -- /chemin/vers/pandite-mcp/bin/python -m app.mcp_server
```

## Claude Desktop

Dans Claude Desktop, menu Réglages > Développeur > Modifier la configuration : cela ouvre `claude_desktop_config.json` (sous macOS dans `~/Library/Application Support/Claude/`, sous Windows dans `%APPDATA%\Claude\`), et ajoutez l’entrée suivante. Remplacez les chemins et retirez `PANDITE_PASSWORD` si l’instance est sans protection par mot de passe. `PYTHONPATH` permet à Claude Desktop de retrouver le dépôt depuis son propre répertoire de travail. Sous Windows, doublez les barres obliques inverses dans le JSON. Quittez complètement puis relancez Claude Desktop. [Documentation de configuration](https://py.sdk.modelcontextprotocol.io/get-started/real-host/).

```json
{
  "mcpServers": {
    "pandite": {
      "command": "/chemin/vers/pandite-mcp/bin/python",
      "args": ["-m", "app.mcp_server"],
      "env": {
        "PYTHONPATH": "/chemin/vers/pandite",
        "PANDITE_URL": "http://127.0.0.1:8765",
        "PANDITE_PASSWORD": "<mot-de-passe>",
        "PANDITE_MCP_ACCEPT_TERMS": "1"
      }
    }
  }
}
```

## Outils

- `detect_type` détecte et normalise une valeur, par exemple `exemple-mcp@example.invalid`.
- `search` attend la fin de la recherche et renvoie son identifiant et un aperçu. En mode `avancé`, PANDITE utilise le catalogue WhatsMyName étendu pour les pseudos.
- `get_results` relit par identifiant les résultats que le serveur conserve pour la session HTTP du MCP via `GET /api/history/{id}/results`. La réponse résume les résultats dans la limite de taille commune.
- `list_history` liste jusqu’à 20 recherches de la session sur l’instance PANDITE.
- `build_dorks` construit une requête sans l’exécuter. Le paramètre facultatif `modèle` est l’indice à partir de zéro des modèles du type choisi dans l’écran Dorks.

Les réponses sont bornées à 12 000 octets de texte JSON. Dans les réponses contenant des listes, `tronqué` signale que des entrées ont été omises. Le dossier du rapport (écran Rapport) n’est pas modifiable depuis MCP : il se gère depuis l’écran Rapport et se conserve sur le serveur.
