# HTTPS facultatif

En HTTP, le mot de passe envoyé à la connexion et les cookies envoyés ensuite
circulent en clair, même sur le réseau local. HTTPS chiffre les échanges entre
le navigateur et le proxy. Gardez la liaison HTTP entre le proxy et PANDITE sur
la même machine ou sur un réseau privé réservé à ces services.

## Réglages PANDITE

- `PANDITE_COOKIE_SECURE=1` ajoute l’attribut `Secure` aux cookies d’accès et de
  session. Le navigateur les réserve alors aux connexions sécurisées. Ce réglage
  ne configure ni TLS ni une redirection HTTP.
- `PANDITE_TRUSTED_PROXY` prend l’adresse IP du proxy qui se connecte
  directement à PANDITE, ou un réseau CIDR réservé aux proxys. Le lanceur
  `python -m app.server`, utilisé aussi par Compose et les lanceurs du dépôt,
  ne transmet à l’application l’IP issue de `X-Forwarded-For` et le schéma issu
  de `X-Forwarded-Proto` que si l’adresse source correspond à ce réglage.
  L’IP sert notamment à limiter les échecs de connexion. Un schéma
  `https` ajoute aussi `Secure` aux cookies. Lorsque le proxy est déclaré,
  PANDITE demande un mot de passe même en écoute locale, sauf si
  `PANDITE_ALLOW_NO_PASSWORD=1` a été explicitement activé.

Avec les deux variables omises, le lanceur ignore les en-têtes transmis, et
PANDITE conserve son accès HTTP habituel. Pour un lancement manuel directement
avec la CLI d’Uvicorn, utilisez `--no-proxy-headers` pour ignorer ces en-têtes
ou `--proxy-headers --forwarded-allow-ips <IP-ou-CIDR>` pour les traiter.
[Configuration d’Uvicorn](https://uvicorn.dev/settings/)

## Caddy avec Docker Compose

1. Dans `.env`, gardez `PANDITE_BIND=127.0.0.1` pour que le port HTTP de
   PANDITE reste local à l’hôte. Configurez `PANDITE_PASSWORD` si la base
   n’a pas encore de mot de passe. Ajoutez `PANDITE_COOKIE_SECURE=1`.
2. Renseignez `PANDITE_HTTPS_BIND` avec l’adresse LAN du serveur pour ouvrir
   les ports 80 et 443 aux appareils du LAN. Par défaut, ces ports n’écoutent
   que sur `127.0.0.1`. Faites résoudre `pandite.home.arpa` vers l’adresse du
   serveur dans votre DNS local ou dans le fichier hosts de chaque client.
   Vous pouvez changer ce nom avec `PANDITE_HTTPS_HOST`.
3. Démarrez Caddy et relevez son IP sur le réseau Compose.

   ```sh
   docker compose --profile https up -d --build
   docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' \
     "$(docker compose --profile https ps -q caddy)"
   ```

   Reportez cette IP dans `.env` comme `PANDITE_TRUSTED_PROXY`, puis appliquez
   le réglage avec `docker compose --profile https up -d pandite`. Vérifiez
   l’IP de Caddy chaque fois que son conteneur ou son réseau est recréé.
4. Le [Caddyfile fourni](../deploy/Caddyfile) utilise `tls internal`.
   Récupérez le certificat **public** de l’autorité locale et importez-le dans
   les magasins de confiance des appareils ou navigateurs qui se connecteront.

   ```sh
   docker compose --profile https cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
   ```

   Ouvrez ensuite `https://pandite.home.arpa`. Le profil `https` active Caddy
   et sa redirection HTTP vers HTTPS. Le service PANDITE conserve son port HTTP
   sur l’hôte pour le proxy local ou l’administration.

Pour un certificat public, renseignez votre domaine avec `PANDITE_HTTPS_HOST`
et retirez la directive `tls internal` du Caddyfile. Configurez le DNS et les
conditions du challenge ACME pour que Caddy puisse valider le domaine.
[Guide HTTPS de Caddy](https://caddyserver.com/docs/quick-starts/https)

## Zoraxy, Nginx Proxy Manager ou Traefik déjà en place

1. Créez une route HTTPS pour votre nom d’hôte, avec son certificat et, si vous
   le souhaitez, une redirection HTTP vers HTTPS au niveau du proxy. Utilisez
   la cible HTTP `127.0.0.1:8765` si le proxy peut atteindre le port local
   de l’hôte, ou `pandite:8765` depuis le même réseau Compose.
2. Préservez le `Host` d’origine. Configurez le proxy frontal pour qu’il
   transmette le schéma réel et l’adresse du visiteur dans
   `X-Forwarded-Proto` et `X-Forwarded-For`, en supprimant ou en remplaçant
   les valeurs que des clients directs pourraient fournir.
3. Définissez `PANDITE_COOKIE_SECURE=1` et `PANDITE_TRUSTED_PROXY` avec
   l’IP source du proxy telle que PANDITE la voit. Elle peut être différente
   de l’IP publique du proxy en conteneur. Redémarrez PANDITE avec ces
   variables. Avec Compose, ajoutez-les dans `.env` et lancez
   `docker compose up -d pandite` sans le profil Caddy.
