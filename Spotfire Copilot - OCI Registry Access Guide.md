# Spotfire Copilot™ Installation Guide — OCI Registry Access and Setup

## Introduction

This guide is for Spotfire administrators deploying Spotfire Copilot. The container
images needed for deployment are available through an OCI (Open Container
Initiative) registry. Use this guide to request access, authenticate, validate
artifact pulls, and select versions.

For deployment instructions, see the [backend setup](Spotfire%20Copilot%20Backend%20Services/Spotfire%20Copilot%20-%20Installation%20Guide%20-%20Backend%20Setup.md),
[frontend setup](Spotfire%20Copilot%20Client%20Extension/Spotfire%20Copilot%20-%20Installation%20Guide%20-%20Frontend%20Setup.md),
and [data loaders installation](Spotfire%20Copilot%20Backend%20Services/Spotfire%20Copilot%20-%20Data%20Loaders%20Installation%20Guide.md) guides.

## Requirements

You must have the **Spotfire Enterprise SKU** to access the registry. Open a case
in the [Support Portal](https://support.tibco.com/) requesting access to the
Spotfire Copilot OCI registry, and select **Spotfire Server** as the product.
Spotfire Support will provide credentials with pull/read access:

- Registry username
- Registry password or access token

## Contents of the OCI registry

The registry contains the following container images, among others:

| Artifact | Image repository |
|---|---|
| Spotfire Copilot orchestrator (also used for the admin console) | `copilotoci.azurecr.io/spotfirecopilot/llm-orchestrator` |
| Spotfire Copilot PyPDF data loader | `copilotoci.azurecr.io/spotfirecopilot/data-loader-pdf-pypdf` |
| Spotfire Copilot Unstructured data loader | `copilotoci.azurecr.io/spotfirecopilot/data-loader-pdf-unstruct` |
| Spotfire Copilot Azure Cognitive Search PDF data loader | `copilotoci.azurecr.io/spotfirecopilot/azcog-data-loader-pdf` |
| Spotfire Copilot Azure Cognitive Search Blob data loader | `copilotoci.azurecr.io/spotfirecopilot/azcog-data-loader-azblob` |

**Versions change over time.** These repository names do not include a version
tag. Before pulling an image, check the [component versions](README.md#component-versions)
and the relevant deployment guide, then append the correct, approved image tag
for your deployment. Do not copy a version from an older example without checking
that it is appropriate.

## Registry artifact details

### Standard artifact source pattern

- Registry host: `copilotoci.azurecr.io`
- Repository prefix: `spotfirecopilot`
- Container image: `copilotoci.azurecr.io/spotfirecopilot/<artifact-name>:<image-tag>`
- Helm chart: `oci://copilotoci.azurecr.io/spotfirecopilot/<artifact-name>`

## Steps for using the OCI registry

### Login commands

On the machine that will pull the artifacts, authenticate each tool you use:

```bash
docker login copilotoci.azurecr.io
helm registry login copilotoci.azurecr.io
```

Cloud and Kubernetes runtimes also need registry credentials to pull images; see
the platform-specific instructions in the deployment guides.

### Access validation

Use the appropriate command to validate image or chart access. Replace each
placeholder with the actual artifact name and the **correct, approved version**
for your deployment before running it. Version numbers change; not every
artifact is a Helm chart.

```bash
docker pull copilotoci.azurecr.io/spotfirecopilot/<artifact-name>:<image-tag>

helm show chart oci://copilotoci.azurecr.io/spotfirecopilot/<artifact-name> \
  --version <chart-version>
```

### Version selection policy

Use operator-approved versions only:

1. Check the [component versions](README.md#component-versions) and relevant
   deployment guide for the version appropriate to your deployment.
2. Choose an approved chart version and pass it using `--version <chart-version>`.
3. Choose an approved image tag and set it in the Helm values file or Compose
   environment configuration, as applicable.
4. Do not assume a fixed chart-to-image mapping unless your platform team
   publishes one. Pin the selected versions in deployment automation.

## Help and support

### Best practices

- Validate pull access before deployment, not during incident response.
- Use least-privilege OCI credentials for runtime environments.
- Rotate credentials and tokens regularly.

### Troubleshooting common issues

- **Authentication fails:** log in again, verify the credentials are for
  `copilotoci.azurecr.io`, and confirm they have pull access.
- **Artifact not found:** check the `spotfirecopilot` prefix, artifact name,
  image tag or chart version.
- **Helm works but Docker does not, or vice versa:** authenticate with both tools
  and check each tool's local credential helper.

### Helpful links

- [Download Spotfire Copilot](https://community.spotfire.com/files/file/190-spotfire-copilot%E2%84%A2/)
- [Agent Registry for Spotfire](Spotfire%20Copilot%20-%20Agent%20Registry%20Overview.md)
- [Backend documentation](Spotfire%20Copilot%20Backend%20Services/Spotfire%20Copilot%20-%20Installation%20Guide%20-%20Backend%20Setup.md)
- [Frontend documentation](Spotfire%20Copilot%20Client%20Extension/Spotfire%20Copilot%20-%20Installation%20Guide%20-%20Frontend%20Setup.md)
- [Data loaders installation guide](Spotfire%20Copilot%20Backend%20Services/Spotfire%20Copilot%20-%20Data%20Loaders%20Installation%20Guide.md)

### Official support

For further assistance, open a case in the
[Support Portal](https://support.tibco.com/) and select **Spotfire Server** as
the product.
