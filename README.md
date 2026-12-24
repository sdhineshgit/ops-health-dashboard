# Daily Health

A small internal site for daily operational health checks. Windows, VMware, Storage, Backup, Database, and Linux each file a RAG status. Management sees one colour per track for any day, and can open the history behind it.

A track is **red** when any check is red, and **amber** when any remaining check is amber. Otherwise it is **green**. Red and amber cannot be saved without a comment that describes the issue.

Anyone can read My track, the management board, history, search, and ITSM without signing in. Filing a check, emailing a report, and admin changes need a login. Run the site on the internal network only, because the comments describe live operational issues.

Change the admin password before anyone else can reach the site. The defaults in `docker-compose.yml` are username `admin` and password `change-me`. Override them when you start the container:

```powershell
$env:ADMIN_PASSWORD="a-long-password"
$env:SESSION_SECRET="a-long-random-string"
docker compose up -d --build
```

## Run in Docker

```powershell
docker compose up -d --build
```

Open http://localhost:8080. After an admin saves a certificate and the container restarts, the same port serves HTTPS and HTTP redirects to HTTPS. After a new deploy, reload the page. The pipeline recreates the container so the new files are served.

The database is the Docker volume `health-data`, mounted at `/data/health.db`. Submissions survive container rebuilds. The calendar day follows `TZ` in `docker-compose.yml` (default `Asia/Kolkata`). Change that value if the operations day is judged in another timezone, then recreate the container.

To stop it:

```powershell
docker compose down
```

`docker compose down` keeps the volume. `docker compose down -v` deletes the saved checks.

## Deploy to k3s

The site can keep its filings in the built-in file on the pod volume, or an admin can switch it to Postgres from the Admin page. The password is saved on the volume in `/data/database.json` and is not shown again. The switch is kept only after a successful connection. If that Postgres database is empty, the current filings are copied across.

An air-gapped cluster must not pull from Docker Hub or GitHub. Build the image on a GitLab runner that can reach your internal Python image and pip mirror, push it to the GitLab container registry, and let k3s pull only that image. The running site does not call out to the internet. The ITSM page calls only the address saved on the Admin page.

### GitLab

1. In GitLab, create a blank project named `ops-health-dashboard`.
2. Open **Edit > Web IDE**. Upload this folder, or push it from your PC to the project's Git remote. The Web IDE edits the files. The pipeline on the runner builds and deploys them.
3. Before the first pipeline, open **Settings > CI/CD > Variables** and add:

| Variable | Type | Purpose |
| --- | --- | --- |
| `KUBE_CONFIG` | File | Kubeconfig whose `server` address the runner can reach |
| `ADMIN_PASSWORD` | Masked | Admin login password |
| `SESSION_SECRET` | Masked | Cookie signing secret |
| `BASE_IMAGE` | Variable | Internal Python image, for example `registry.example.internal/mirror/python:3.12-slim` |
| `PIP_INDEX_URL` | Variable | Internal pip mirror |
| `PIP_TRUSTED_HOST` | Variable | Host name of that mirror when it uses a private certificate |
| `INSTALL_OS_PACKAGES` | Variable | `0` when the base image already includes tzdata and the runner cannot reach Debian |
| `DOCKER_IMAGE` | Variable | Internal Docker client image |
| `DOCKER_DIND_IMAGE` | Variable | Internal Docker-in-Docker image |
| `KUBECTL_IMAGE` | Variable | Internal image that contains kubectl |
| `HEALTH_HOST` | Variable | Optional ingress host. Defaults to `health.internal` |
| `ADMIN_USERNAME` | Variable | Optional. Defaults to `admin` |

4. If your other app's pipeline uses a runner tag, open `.gitlab-ci.yml` in the Web IDE, uncomment `tags`, and set that same tag on the deploy job. If that pipeline builds with a different tool than Docker-in-Docker, copy its build job and keep the `--build-arg` lines. This file expects a Linux shell. If that runner is Windows, copy the shell from the other app and keep the same kubectl steps.
5. Commit on the default branch. The pipeline tests, pushes `$CI_REGISTRY_IMAGE`, creates the `registry-pull` secret, and applies `deploy/k3s`.
6. Point DNS for the ingress host at a k3s node. Sign in as admin and, if you want Postgres, open Admin and save the host, port, database name, user, and password. Use SSL mode `disable` or `prefer` for a database on the internal network.

The k3s nodes need to pull from the GitLab registry. They do not need Docker Hub, PyPI, or GitHub.

### GitHub

Pushes to `main` can still run `.github/workflows/deploy.yml` where the runner and the cluster can reach GitHub. That workflow publishes to GitHub Container Registry and is not suitable for an air-gapped cluster. The database volume is 1Gi on the k3s `local-path` storage class, mounted at `/data`.

GitHub Actions secrets:

| Secret | Purpose |
| --- | --- |
| `KUBE_CONFIG` | Base64 kubeconfig whose `server` address the runner can reach |
| `ADMIN_PASSWORD` | Admin login password |
| `SESSION_SECRET` | Cookie signing secret |
| `GHCR_PULL_TOKEN` | Personal access token with `read:packages`, so k3s can pull a private image |
| `ADMIN_USERNAME` | Optional. Defaults to `admin` |

Optional repository variable `HEALTH_HOST` replaces the ingress host `health.internal`. k3s Traefik serves that host on port 80.

To apply the same manifests by hand after the image is already on the node:

```powershell
kubectl apply -f deploy/k3s/namespace.yaml
kubectl -n ops-health create secret generic ops-health-config --from-literal=ADMIN_USERNAME=admin --from-literal=ADMIN_PASSWORD=a-long-password --from-literal=SESSION_SECRET=a-long-random-string
kubectl apply -k deploy/k3s
```

Remove `imagePullSecrets` from `deploy/k3s/deployment.yaml` when the image is already on the node and no registry pull is required. `deploy/k3s/secret.example.yaml` shows the secret shape and is not applied by Kustomize.

## Run without Docker

```powershell
py -m pip install -r requirements.txt
$env:ADMIN_PASSWORD="a-long-password"
$env:SESSION_SECRET="a-long-random-string"
py -m app.serve
```

The database file is `data/health.db`.

## How teams use it

- **My track** — pick the team and read the checks. Sign in to mark every check green, amber, or red, and save. Today can be updated. Earlier days can be opened, but they cannot be changed.
- **Management** — one card per track for the selected day. Open a card to read the checks and the red or amber comments. Excel, PDF, and Slides download the same day. The slides include the rollup, issues, open tracks, and every check.
- **History** — a colour grid of recent days. Choose a cell to open that day.
- **Admin** — sign in, then add, rename, or remove tracks and checks. The same page sets the company logo, the banner colour, a scrolling news or maintenance notice, the Postgres connection, local and Active Directory users, the HTTPS certificate, and the app and container logs. Signed-in pages welcome the person by name. If a removed track or check was already filed, those past days stay visible. Restore brings it back onto the daily form. SRP2 uses country checkboxes so you can view one country, several countries, or all of them.

## Tests

```powershell
py -m pip install -r requirements-dev.txt
py -m pytest
```
