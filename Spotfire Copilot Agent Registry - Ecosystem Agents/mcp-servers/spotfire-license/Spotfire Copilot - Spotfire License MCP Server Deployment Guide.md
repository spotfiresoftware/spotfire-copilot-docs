# Spotfire License MCP Server Deployment Guide

## Table of Contents

- [1. Introduction](#1-introduction)
  - [1.1 Purpose of This Document](#11-purpose-of-this-document)
  - [1.2 Scope](#12-scope)
- [2. Deployment Inputs](#2-deployment-inputs)
  - [2.1 Required Runtime Configuration](#21-required-runtime-configuration)
  - [2.2 Network Endpoints](#22-network-endpoints)
  - [2.3 Artifact Sources and Access](#23-artifact-sources-and-access)
- [3. Docker Compose Deployment](#3-docker-compose-deployment)
  - [3.1 Create `.env`](#31-create-env)
  - [3.2 Create `docker-compose.yml`](#32-create-docker-composeyml)
  - [3.3 Start](#33-start)
  - [3.4 Environment Variables Reference (.env)](#34-environment-variables-reference-env)
  - [3.5 Key Terms (Quick Reference)](#35-key-terms-quick-reference)
- [4. Kubernetes Deployment (Helm)](#4-kubernetes-deployment-helm)
  - [4.1 Create values file](#41-create-values-file)
  - [4.2 Install](#42-install)
- [5. Post-Deploy Validation](#5-post-deploy-validation)
  - [5.1 Docker Compose](#51-docker-compose)
  - [5.2 Kubernetes](#52-kubernetes)
- [6. Upgrade](#6-upgrade)
  - [6.1 Docker Compose](#61-docker-compose)
  - [6.2 Kubernetes](#62-kubernetes)
- [7. Uninstall](#7-uninstall)
  - [7.1 Docker Compose](#71-docker-compose)
  - [7.2 Kubernetes](#72-kubernetes)
- [8. Troubleshooting](#8-troubleshooting)
- [9. Related Documentation](#9-related-documentation)


## 1. Introduction

### 1.1 Purpose of This Document

This guide explains how to deploy the Spotfire License MCP server (`spotfire-lic`) from OCI artifacts.

### 1.2 Scope

This guide covers Docker Compose and Kubernetes deployment paths, plus validation, upgrade, and uninstall.

## 2. Deployment Inputs

### 2.1 Required Runtime Configuration

- `SF_URL`
- `SF_CLIENT_ID`
- `SF_CLIENT_SECRET`
- `TRANSPORT` (`streamable-http`)
- `HOST`, `PORT`

The Spotfire API client identified by `SF_CLIENT_ID` must be allowed to request these scopes:

| Scope | Used for |
|---|---|
| `api.licenses.write` | All license operations — listing licenses and functions, reading user and group entitlements, and assigning or removing licenses. |
| `user-directory.write.all` | Listing users and groups. |

> **Security note.** Every call the MCP server makes — including read-only lookups — uses this API client, so anyone who can call the MCP server (directly or through the License Management Agent) acts with these permissions, not their own. Use a dedicated API client, enable `MCP_AUTH_ENABLED` for inbound calls, and restrict who can reach the server: **Allowed Groups** on the MCP server registration in the Orchestrator Admin Console, and **Allowed Agents** in the Copilot preferences for the agent. The current release requires these write scopes even for read operations; a read-only API client is not supported.

Optional MCP-side auth for inbound clients:

- `MCP_AUTH_ENABLED`
- issuer/resource/JWKS/scope settings as applicable

Client-side connection setting:

- `SFLIC_MCP_SERVER_URL=http(s)://<host>/mcp`

### 2.2 Network Endpoints

- Transport endpoint: `http(s)://<host>/mcp`
- Health endpoint: `http(s)://<host>/healthz`
- Ready endpoint: `http(s)://<host>/readyz`

### 2.3 Artifact Sources and Access

Deployment artifacts for this server are pulled from:

- Container image: `copilotoci.azurecr.io/spotfirecopilot/mcp-spotfire-lic:<image-tag>`
- Helm chart: `oci://copilotoci.azurecr.io/spotfirecopilot/mcp-spotfire-lic`

Before deploying, authenticate to the OCI registry:

```bash
helm registry login copilotoci.azurecr.io
docker login copilotoci.azurecr.io
```

Validate artifact access with your credentials:

```bash
helm show chart oci://copilotoci.azurecr.io/spotfirecopilot/mcp-spotfire-lic \
  --version <chart-version>

docker pull copilotoci.azurecr.io/spotfirecopilot/mcp-spotfire-lic:<image-tag>
```

Version selection policy:

- Use operator-approved chart versions (`--version <chart-version>`).
- Use operator-approved image tags (`<image-tag>` in compose/values).
- Do not assume a fixed chart-to-image mapping unless your platform team publishes one.

## 3. Docker Compose Deployment

> Ready-to-use [`docker-compose.yml`](docker-compose.yml) and [`.env.example`](.env.example) are provided alongside this guide in the same folder. Copy [`.env.example`](.env.example) to `.env`, fill in your values, then run `docker compose up -d`.

### 3.1 Create `.env`

```env
MCP_IMAGE_REF=copilotoci.azurecr.io/spotfirecopilot/mcp-spotfire-lic:<image-tag>
HOST=0.0.0.0
PORT=8064
TRANSPORT=streamable-http

SF_URL=https://<spotfire-server>
SF_CLIENT_ID=<client-id>
SF_CLIENT_SECRET=<client-secret>
```

### 3.2 Create `docker-compose.yml`

```yaml
services:
  mcp-spotfire-lic:
    image: ${MCP_IMAGE_REF}
    ports:
      - "8064:8064"
    env_file:
      - .env
```

### 3.3 Start

```bash
docker compose up -d
```

### 3.4 Environment Variables Reference (.env)

| Variable | Required | Description | Example |
|---|---|---|---|
| MCP_IMAGE_REF | Yes | OCI image reference for this server. | copilotoci.azurecr.io/spotfirecopilot/mcp-spotfire-lic:1.0.0 |
| HOST | Yes | Server bind address. | 0.0.0.0 |
| PORT | Yes | Server listening port. | 8064 |
| TRANSPORT | Yes | MCP transport mode. Use `streamable-http` in this guide. | streamable-http |
| SF_URL | Yes | Spotfire Server API base URL. | https://server.example.com |
| SF_CLIENT_ID | Yes | OAuth client ID for Spotfire API access. The client needs the `api.licenses.write` and `user-directory.write.all` scopes (see 2.1). | spotfire-lic-client |
| SF_CLIENT_SECRET | Yes | OAuth client secret for Spotfire API access. | replace-me |
| MCP_AUTH_ENABLED | No | Enables inbound bearer/JWT auth for MCP endpoints. | false |
| MCP_AUTH_TOKENS | Conditional | Comma-separated static bearer tokens. Required when auth is enabled and `MCP_AUTH_JWKS_URL` is empty. | token-a,token-b |
| MCP_AUTH_ISSUER_URL | Conditional | OAuth issuer URL for MCP auth metadata. Required when auth is enabled. | https://auth.example.com |
| MCP_AUTH_RESOURCE_SERVER_URL | Conditional | Public resource server URL for MCP auth metadata. Required when auth is enabled. | https://mcp.example.com |
| MCP_AUTH_REQUIRED_SCOPES | Conditional | Comma-separated scopes enforced for MCP calls when auth is enabled. | user |
| MCP_AUTH_JWKS_URL | No | JWKS endpoint for JWT validation. Leave empty to use static `MCP_AUTH_TOKENS`. | https://auth.example.com/.well-known/jwks.json |
| MCP_AUTH_AUDIENCE | No | Optional JWT audience claim (`aud`) to enforce. | mcp-spotfire-lic |

### 3.5 Key Terms (Quick Reference)

| Term | Meaning in this guide |
|---|---|
| Base URL | Root URL of an external backend API used by the MCP server. |
| Transport | MCP protocol transport mode. This guide uses `streamable-http`. |
| Required = Yes | Must be set for the deployment to function correctly. |
| Required = No | Optional; default behavior is used when omitted. |
| Required = Conditional | Required only when a related mode/setting is enabled. |
| MCP_AUTH_JWKS_URL | URL for JWT signing keys. If empty, use static `MCP_AUTH_TOKENS`. |
| MCP_AUTH_AUDIENCE | Optional JWT `aud` claim value enforced during token validation. |

## 4. Kubernetes Deployment (Helm)

### 4.1 Create values file

```yaml
image:
  registry: copilotoci.azurecr.io
  repository: spotfirecopilot/mcp-spotfire-lic
  tag: "<image-tag>"

env:
  HOST: "0.0.0.0"
  PORT: "8064"
  TRANSPORT: "streamable-http"
  SF_URL: "https://<spotfire-server>"

secretEnv:
  SF_CLIENT_ID: "<client-id>"
  SF_CLIENT_SECRET: "<client-secret>"
```

### 4.2 Install

```bash
helm upgrade --install mcp-spotfire-lic oci://copilotoci.azurecr.io/spotfirecopilot/mcp-spotfire-lic \
  --namespace mcp-spotfire-lic \
  --create-namespace \
  -f values.yaml
```

## 5. Post-Deploy Validation

### 5.1 Docker Compose

```bash
docker compose ps
docker compose logs mcp-spotfire-lic --tail=200
curl -fsS http://localhost:8064/healthz
curl -fsS http://localhost:8064/readyz
```

### 5.2 Kubernetes

```bash
kubectl -n mcp-spotfire-lic get pods
kubectl -n mcp-spotfire-lic get svc
kubectl -n mcp-spotfire-lic logs deploy/mcp-spotfire-lic --tail=200
curl -fsS http://<service-or-ingress-host>/healthz
curl -fsS http://<service-or-ingress-host>/readyz
```

## 6. Upgrade

### 6.1 Docker Compose

```bash
export MCP_IMAGE_REF=copilotoci.azurecr.io/spotfirecopilot/mcp-spotfire-lic:<new-image-tag>
docker compose pull mcp-spotfire-lic
docker compose up -d
```

### 6.2 Kubernetes

```bash
helm upgrade mcp-spotfire-lic oci://copilotoci.azurecr.io/spotfirecopilot/mcp-spotfire-lic -n mcp-spotfire-lic -f values.yaml
```

## 7. Uninstall

### 7.1 Docker Compose

```bash
docker compose down
```

### 7.2 Kubernetes

```bash
helm uninstall mcp-spotfire-lic -n mcp-spotfire-lic
```

## 8. Troubleshooting

1. Spotfire auth failures:
- Validate Spotfire OAuth credentials and admin permissions.
- Confirm the API client is allowed the `api.licenses.write` and `user-directory.write.all` scopes. A client without them fails on every call, including reads.
2. Mutation calls denied:
- Confirm identity permissions for license/group management operations.
3. Transport mismatch:
- Ensure clients target `/mcp` to match deployment mode.

## 9. Related Documentation

See this community site's Spotfire License MCP Server overview and tools reference for mutating vs read-only tool behavior.

For restricting which Copilot users can reach this server and the License Management Agent, see *Security and Access Control* in the [Spotfire License Management Agent User Guide](../../agents/Spotfire%20Copilot%20-%20Spotfire%20License%20Management%20Agent%20User%20Guide.md#security-and-access-control).
