---
description: Start TadaAsk with Docker Compose, sign in, and configure a knowledge base and visitor model.
---

# Quick start

Run the console and backend locally with Docker Compose. Create a project, choose the material visitors can search and add the widget to your website.

## Prepare the configuration {#setup}

Install Git, Docker and the Compose plugin. For a fresh installation, run the following commands. If you already have a checkout, open the repository root and keep existing environment files.

```sh
git clone https://github.com/tada-zako/TadaAsk.git
cd TadaAsk
cp backend/.env.example backend/.env
cp .env.docker.example .env
```

The root `.env` controls the port and public URL. Keep the defaults for local use. Edit `backend/.env` before starting the service.

- Set `ADMIN_USERNAME` and `ADMIN_PASSWORD` to your own console login and a strong password.
- Set `JWT_SECRET_KEY` to a new secret for signing login tokens.
- Set `PROVIDER_API_KEY_ENCRYPTION_KEY` to a Fernet key for encrypting provider credentials.
- For a fresh install, set `PROVIDER_API_KEY_PREVIOUS_ENCRYPTION_KEYS` to `""`. The example placeholders for old keys prevent initialization.

Use Python 3 to generate the token secret and encryption key locally, in that order. Keep both values safe and exclude the environment files from version control.

```sh
python -c "import secrets; print(secrets.token_hex(32))"
python -c "import base64, secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
```

## Start the services {#start}

Run these commands from the repository root.

```sh
docker compose up -d --build
docker compose ps
```

The first startup may download embedding and reranking models. Wait for both services to be ready, then sign in to the local console at `http://localhost:8080` with your admin credentials. Use `docker compose logs -f backend` to check download and startup progress.

The default port binds to `127.0.0.1` on the host. The `tadaask-data` volume mounts at `/app/data` in the backend and stores SQLite, vector indexes, uploads and model caches. Stop the services with `docker compose down`. Adding `-v` deletes the volume.

## Configure your knowledge base {#sources}

1. Create a project in the console and open **Sources → Create source**. Start with material suitable for public use.
2. Upload local files, or choose a web crawl, enter the full URL of each page and sync the crawl.
3. Select the files or pages in the item list, start indexing and wait for it to finish. Syncing a page downloads it. Indexing makes its contents searchable.
4. Review the source before making it public for visitor retrieval. Open the project and choose **Import source** to link it.

Visitors can search indexed content from public sources linked to this project. Admin searches can also include private sources.

## Enable visitor questions {#visitor}

Configure a provider under **API Keys** and enable a model. Open the visitor assistant in project settings, select the default model, turn on **Use knowledge base** and save. Check costs and data handling before using an external provider.

Visitors' browsers need access to your TadaAsk service. For a public site, configure an HTTPS reverse proxy, set `TADAASK_PUBLIC_URL` in the root `.env` to the service URL, such as `https://ask.example.com`, and run `docker compose up -d --build` again. Follow the [Widget guide](./widget.md) to register your site and copy the snippet.
