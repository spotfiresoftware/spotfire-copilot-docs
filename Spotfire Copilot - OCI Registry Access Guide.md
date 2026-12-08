# Spotfire Copilot — OCI Registry Access and Artifact Sources

This guide is for administrators deploying Spotfire Copilot. It covers access to the
OCI (Open Container Initiative) registry used for Copilot container images and
other deployment artifacts, including those for Ecosystem Agents.

## Request access

You must have the **Spotfire Enterprise SKU** to access the registry. Open a case
in the [Support Portal](https://support.tibco.com/) requesting access to the
Spotfire Copilot OCI registry, and select **Spotfire Server** as the product.
Spotfire Support will provide a registry username and password or access token
with pull/read access.

## Registry and artifacts

The registry host is `copilotoci.azurecr.io`, and the repository prefix is
`spotfirecopilot`. Image references and Helm chart references have these forms:

- Container image: `copilotoci.azurecr.io/spotfirecopilot/<artifact-name>:<image-tag>`
- Helm chart: `oci://copilotoci.azurecr.io/spotfirecopilot/<artifact-name>`

Examples of container image repositories include:

| Component | Image repository |
|---|---|
| Orchestrator (also used for the admin console) | `copilotoci.azurecr.io/spotfirecopilot/llm-orchestrator` |
| PyPDF data loader | `copilotoci.azurecr.io/spotfirecopilot/data-loader-pdf-pypdf` |
| Unstructured data loader | `copilotoci.azurecr.io/spotfirecopilot/data-loader-pdf-unstruct` |
| Azure Cognitive Search PDF data loader | `copilotoci.azurecr.io/spotfirecopilot/azcog-data-loader-pdf` |
| Azure Cognitive Search Blob data loader | `copilotoci.azurecr.io/spotfirecopilot/azcog-data-loader-azblob` |

This list is not exhaustive. See the relevant deployment guide for its artifact
names and supported versions.

## Log in and validate access

On the machine that will pull the artifacts, authenticate each tool you use:

```bash
docker login copilotoci.azurecr.io
helm registry login copilotoci.azurecr.io
```

For example, validate image or chart access using the appropriate command below.
Replace the placeholders with an actual artifact name and an approved tag or
chart version before running the command; not every artifact is a Helm chart.

```bash
docker pull copilotoci.azurecr.io/spotfirecopilot/<artifact-name>:<image-tag>

helm show chart oci://copilotoci.azurecr.io/spotfirecopilot/<artifact-name> \
  --version <chart-version>
```

Cloud and Kubernetes runtimes also need registry credentials to pull images; see
the platform-specific instructions in the deployment guides.

## Select versions and operate securely

- Choose approved image tags and chart versions using the relevant deployment
  guide and your organisation's policies. See the
  [component versions](README.md#component-versions) for the latest versions
  documented in this repository.
- Pin image tags and chart versions in deployment automation. Do not assume a
  fixed chart-to-image mapping unless your platform team publishes one.
- Validate pull access before deployment, use least-privilege credentials, and
  rotate credentials and tokens regularly.

## Troubleshooting

- **Authentication fails:** log in again, verify the credentials are for
  `copilotoci.azurecr.io`, and confirm they have pull access.
- **Artifact not found:** check the `spotfirecopilot` prefix, artifact name,
  image tag or chart version.
- **Helm works but Docker does not, or vice versa:** authenticate with both tools
  and check each tool's local credential helper.

For further assistance, open a case in the
[Support Portal](https://support.tibco.com/) and select **Spotfire Server** as
the product.

## Related documentation

- [Backend setup](Spotfire%20Copilot%20Backend%20Services/Spotfire%20Copilot%20-%20Installation%20Guide%20-%20Backend%20Setup.md)
- [Data loaders installation](Spotfire%20Copilot%20Backend%20Services/Spotfire%20Copilot%20-%20Data%20Loaders%20Installation%20Guide.md)
- [Frontend setup](Spotfire%20Copilot%20Client%20Extension/Spotfire%20Copilot%20-%20Installation%20Guide%20-%20Frontend%20Setup.md)
- [Agent Registry overview](Spotfire%20Copilot%20-%20Agent%20Registry%20Overview.md)
- [Ecosystem Agent deployment guides](Spotfire%20Copilot%20Agent%20Registry%20-%20Ecosystem%20Agents/README.md)
