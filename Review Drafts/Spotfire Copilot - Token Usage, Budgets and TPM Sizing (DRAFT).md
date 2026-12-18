# Spotfire Copilot — Token Usage, Token Budgets, and TPM Sizing (DRAFT FOR REVIEW)

> **Status:** Draft for review — not yet merged into the published guides.
> **Verified against:** `copilot-backend-services` branch `fix-minor/quick-wins` @ `7455687` (28 Oct 2026) and `spotfire-copilot-extension` branch `gen-2.3.6` @ `48daae29` (3 Aug 2026).
> **Proposed placement:**
> - Part A → replaces/extends **Admin Console Guide §5.2 Token Usage tab**
> - Part B → new **Admin Console Guide §5.3 Token Budgets**
> - Part C → **Backend Setup Guide, Appendix E — LLM Rate Limits and TPM Best Practices**, cross-linked from the Admin Console, Data Loaders, and Frontend Setup guides
>
> Items marked **[REVIEW]** need confirmation from engineering or product before publishing.

---

## Part A — Understanding Token Usage

### A.1 What a token is

LLM providers measure and bill usage in **tokens** — fragments of text roughly 4 characters (about ¾ of an English word) long. Non-English text, code, and JSON usually produce more tokens per character. Every Copilot request consumes two kinds of tokens:

| Metric | What it measures | What drives it in Spotfire Copilot |
|---|---|---|
| **Prompt tokens** (input) | Everything the orchestrator *sends* to the model for one call | System prompt for the feature, the user's question, conversation history, retrieved knowledge-base chunks, tool definitions, tool/query results returned by the Spotfire client, and any image (e.g. *Explain Visualization* screenshots) |
| **Completion tokens** (output) | Everything the model *writes back* | Length of the answer, generated SQL, visualization specification, or Python data function code |
| **Total tokens** | Prompt + completion | This is the value counted against token budgets (see Part B) |

Prompt tokens are almost always the larger share. A typical knowledge-base question sends several thousand prompt tokens and receives a few hundred completion tokens.

### A.2 What makes prompt tokens grow

| Factor | Setting | Effect |
|---|---|---|
| **Conversation history** | Client preference **Message History Size** (default `10` exchanges) | Each prior question/answer pair is re-sent on every turn. Long conversations cost more per question. Older turns are periodically summarised to keep this bounded. |
| **Knowledge-base chunks** | Client preferences **RAG Top K** (default `5`) and **RAG Min Relevance Score** | For each selected knowledge base, the client retrieves up to *Top K* chunks, drops chunks below the minimum relevance score, and caps the retrieved context at about 12,000 characters (roughly 3,000 tokens) per message. |
| **Repeated RAG context in history** | Client preference **Strip RAG Context from History** (default `true`) | When disabled, retrieved chunks from earlier turns are re-sent with every later turn. Keep enabled. |
| **Intent detection** | — | When a user types a free-text question, the client first makes a short classification call to the `fast` model to choose the feature. Welcome buttons and intents picked from the `/` menu skip this call. |
| **Multi-step features** | — | Features where Copilot calls a tool and then continues (for example *Specific Data Question*: generate SQL → Spotfire executes it → model reads the result) make **one model call per step**. Failed SQL is regenerated up to five times, and a tool-using answer can take up to 15 round trips before Copilot pauses and asks the user whether to continue. |
| **Images** | — | *Explain Visualization* and *Explain Page* send screenshots to the `vision` model. Image tokens depend on the provider and image size. |

> **Verified in extension source:** the client's **RAG Top K** default is `5` (matching the Frontend guide). The orchestrator's `DEFAULT_RAG_TOPK=10` applies only to callers that send no value; the Spotfire client always sends its own value.

### A.3 Reading the Token Usage tab

Every assistant message is stamped with the `prompt_tokens`, `completion_tokens`, and `total_tokens` that the **LLM provider** reported for that call. The **Token Usage** tab aggregates those values.

- **Period** — `week`, `month`, `quarter`, `year`, `all`, or a custom number of days.
- **Filter** — by user ID or by OAuth2 client ID.
- **Per-client view** — each OAuth2 client shows its usage for the current month against its budget, if one is set (see Part B).

The Token Usage tab is **admin-only**.

> **[REVIEW]** Admin Console Guide §3 currently says standard users can see "their own token usage". In code, `/stats/token-usage` is `@require_admin`. Confirm and correct §3.

### A.4 What the Token Usage tab does **not** include

The tab shows **chat-model tokens consumed by user requests through `/orchestrator`**. It does **not** include:

| Not included | Where it is consumed | Why it matters |
|---|---|---|
| **Embedding tokens when loading documents** | Data Loader (`/load`, `/load_spotfire_docs`) | Large PDF loads can consume hundreds of thousands of embedding tokens. See Part C. |
| **Embedding tokens for each knowledge-base question** | Orchestrator, one short embedding call per RAG query | Small (tens of tokens per question), but billed by your provider. |
| **Background conversation summarisation** | Orchestrator background daemon (`SUMMARIZER_MAX_TOKENS`, default `4096`) | Periodic, proportional to conversation volume. |
| **Nightly RAG index enrichment** | Orchestrator daemon, ~02:00 UTC | One short LLM call per new or changed index to generate a display name and description. |
| **Calls made by Ecosystem Agents** | Agent Server, using its own model configuration or an LLM gateway | Tracked by the agent server or your LLM gateway, not by the orchestrator. Domain Agents (Agent Registry) relay their LLM calls through the orchestrator instead. |

> **[REVIEW]** Confirm whether Domain Agent calls relayed through the orchestrator appear in the Token Usage tab and count against the Agent Registry OAuth2 client's budget.

**Consequence:** your LLM provider's bill will be **higher** than the Token Usage tab total. Use the tab to compare users, clients, and trends; use your provider's billing console for cost reconciliation.

If your provider does not return usage data for a call (rare), that call is recorded as `0` tokens. The answer was still generated.

---

## Part B — Token Budgets

### B.1 What a token budget is

An administrator can set a **monthly token budget** on any **OAuth2 client**. When a client has used its budget for the current month, the orchestrator rejects further requests from that client until the next month starts, or until an administrator raises or extends the budget.

| Property | Value |
|---|---|
| **Unit** | Tokens (prompt + completion, as reported by the LLM provider). There is **no** currency or cost conversion. |
| **Period** | Calendar month, **UTC**. Usage resets automatically on the first request of a new month. |
| **Scope** | Per **OAuth2 client** — not per individual user. |
| **Default** | Unlimited (no budget). |
| **Applies to** | Requests authenticated with an OAuth2 client token (the Spotfire client, scripts, integrations). Requests from users signed in with a username and password are not subject to a client budget. |
| **Counts** | Chat-model tokens on `/orchestrator` requests — the same calls shown in the Token Usage tab. The exclusions in Part A §A.4 also apply here. |

### B.2 Budgets are shared by everyone using the same client

The Spotfire client authenticates with the **Orchestrator Client ID** and **Orchestrator Client Secret** preferences. Every Spotfire user whose group resolves to the same client ID **shares one budget**.

To give different departments separate budgets:

1. In the Admin Console, create one OAuth2 client per department (**OAuth Clients → Create Client**, profile `spotfire_client`).
2. In Spotfire **Administration Manager → Preferences → Copilot → Orchestrator Configuration**, set the matching client ID and secret on each department's group.
3. Set a budget on each client.

### B.3 Setting, extending, and clearing a budget

All budget actions are **admin-only** and are performed on the **Token Usage** tab, in the per-client view.

| Action | Button | Effect |
|---|---|---|
| **Set a budget** | **✏️ Set budget** | Enter a whole number of tokens per month (for example `20000000`). Takes effect on the client's next request. |
| **Set and reset usage** | **✏️ Set budget** → *reset usage* option | Sets the budget **and** resets this month's consumed tokens to `0`, giving the client a fresh allowance starting now. |
| **Remove the budget** | **✏️ Set budget** → leave the value blank | Client becomes unlimited. |
| **Temporary top-up** | **➕ Extend** | Adds extra tokens for the **current month only**. The extension expires automatically at month rollover; you do not need to remember to remove it. Only available on clients that already have a budget. |

The per-client usage bar shows usage against the budget. When an extension is active, it shows both the base budget and the effective (base + extension) budget.

Equivalent REST calls (admin token required):

```bash
# Set a 20M token monthly budget (blank value = unlimited)
curl -X PUT "http://<host>:8081/admin/oauth2-clients/<client_id>/budget" \
  -H "Authorization: Bearer <admin_token>" \
  -F monthly_token_budget=20000000 -F reset_usage=false

# Grant 2M extra tokens for this month only
curl -X POST "http://<host>:8081/admin/oauth2-clients/<client_id>/budget/extend" \
  -H "Authorization: Bearer <admin_token>" \
  -F extra_tokens=2000000
```

### B.4 What happens as the budget is used

| Usage | Behaviour |
|---|---|
| Below the warning threshold | Normal. |
| At or above the warning threshold (default **90%** of the effective budget) | Requests still succeed. Each response carries a `token_budget` object with `warning: true` and the `remaining` tokens, and the Copilot panel shows a banner: *"Monthly token budget is running low. N of M tokens remain for YYYY-MM. Contact your administrator if you need more capacity."* Change the threshold with the orchestrator environment variable `TOKEN_BUDGET_WARN_PCT` (for example `0.8` for 80%). |
| At or over the effective budget | Requests are rejected **before** the model is called with **HTTP 422**, `error_type: token_budget_exceeded`, and a message such as *"Monthly token budget exhausted for 2026-07: 150000 of 150000 tokens used. Contact your administrator to increase the budget."* The Copilot panel shows **Monthly token budget exhausted** with the period, tokens used, and tokens remaining. |

Notes:

- HTTP **422** means "budget exhausted". HTTP **429** means "the LLM provider rate-limited the request" (see Part C). They have different causes and fixes.
- The check happens before each request, but usage is only known after the model responds. The request that crosses the limit is allowed to finish, so a client can end the month slightly over budget.
- If the orchestrator cannot read budget data from its database, it logs a warning and **allows** the request. Budgets never take the service down.

> **[REVIEW]** Add screenshots of the budget warning banner and the budget-exhausted message.

### B.5 Why the budget bar and the enforcement counter can differ

The orchestrator enforces budgets with a running per-client counter for the current month. The Admin Console's budget history view recalculates usage from stored conversation messages. The two can differ slightly, for example after conversations are deleted, after a **reset usage**, or for months before budgets were enabled. **Enforcement always uses the running counter.**

### B.6 Choosing a budget value

Start from expected usage, then adjust after the first month using the Token Usage tab:

$$
\text{Monthly budget} \approx \text{active users} \times \text{questions per user per working day} \times \text{tokens per question} \times \text{working days} \times 1.2
$$

| Workload | Typical tokens per question |
|---|---|
| HowTo / knowledge-base question | 6,000 – 10,000 |
| Create or modify visualization | 3,000 – 8,000 |
| Specific Data Question (including the SQL round trip) | 6,000 – 15,000 |
| Explain Visualization / Explain Page (with image) | 3,000 – 10,000 |

> **[REVIEW]** The per-feature ranges above are estimates derived from default settings (10 history exchanges, Top K 10, ~500-token chunks). Replace them with measured medians from the Token Usage tab of a reference deployment before publishing.

**Example:** 50 users × 20 questions/day × 8,000 tokens × 21 working days × 1.2 ≈ **200 million tokens/month**.

---

## Part C — LLM Rate Limits and TPM Best Practices

Spotfire Copilot does not host language models. Every answer, embedding, and summary is produced by the model deployments you configure (Backend Setup Guide **§4** and **§11 → Model category overrides**). Your LLM provider limits how fast those deployments can be used. This section explains how Copilot consumes that capacity, what to consider when configuring deployments, and how to troubleshoot rate-limit errors.

> **No minimum TPM or RPM is prescribed.** Spotfire has not published validated performance benchmarks for Copilot. Size capacity from your provider's quota documentation and your own observed usage.

### C.1 TPM, RPM, and Copilot token budgets

| Limit | Set by | Controls | When exceeded, the orchestrator returns |
|---|---|---|---|
| **Tokens per minute (TPM)** | Your LLM provider, per deployment or quota | How many tokens a deployment accepts per minute | HTTP **429**, `error_type: rate_limit` (with `retry_after` when the provider supplies one) |
| **Requests per minute (RPM)** | Your LLM provider | How many calls a deployment accepts per minute, regardless of size | HTTP **429**, `error_type: rate_limit` |
| **Provider usage quota** | Your LLM provider account or subscription | Total usage allowed on the account | HTTP **503**, `error_type: quota_exceeded` |
| **Copilot monthly token budget** | Your Copilot administrator, per OAuth2 client | Total tokens a client may consume in a calendar month | HTTP **422**, `error_type: token_budget_exceeded` — rejected before any model call |

TPM and RPM limit **throughput** — how much traffic a deployment accepts at once. A token budget limits **monthly consumption** (Part B). They are independent: a client can be well within its budget and still receive 429 errors in a busy minute, and raising provider TPM does not lift an exhausted budget.

The orchestrator does not queue or throttle requests, and does not add its own retry logic for chat requests. A provider rate-limit error is returned to the Spotfire client, which shows the error type and suggested action in the Copilot panel (see C.5).

### C.2 What drives Copilot's LLM usage

| Factor | Configured in | Effect |
|---|---|---|
| **RAG Top K** | Spotfire preferences **RAG Top K** (default `5`) and **RAG Min Relevance Score** (Frontend Setup → RAG Settings) | For each selected knowledge base, the Spotfire client retrieves up to *Top K* chunks, drops chunks below the minimum relevance score, and caps the retrieved context at about 12,000 characters per message. Higher values mean more tokens per knowledge-base question. (`DEFAULT_RAG_TOPK` in Backend Setup §11 applies only to callers that send no value.) |
| **Message History Size** | Spotfire preference **Message History Size** (Frontend Setup → Chat & History Settings) | Previous exchanges are re-sent with each request. Progressive summarisation compresses long conversations (Backend Setup §11 → Summarization variables). |
| **Strip RAG Context from History** | Spotfire preference (default enabled) | When disabled, retrieved chunks from earlier turns are re-sent with later requests. |
| **Intent detection** | — | When a user types a free-text question, the Spotfire client first sends a short classification request to the `fast` model to choose the feature. Welcome buttons and intents chosen from the `/` menu skip this call. Each typed question therefore uses at least two requests. |
| **Multi-step operations** | — | Some features call the model more than once per user question. For example, *Specific Data Question* generates SQL, Spotfire runs it, and the result is returned for a further model call; failed SQL is regenerated up to five times. A tool-using answer can take up to 15 round trips before Copilot pauses and asks the user whether to continue. Each step is a separate request and counts toward both TPM and RPM. |
| **Image processing** | — | *Explain Visualization* and *Explain Page* send a screenshot to the model mapped to the `vision` category. Providers convert images to tokens using their own rules. |
| **Document ingestion** | Data Loader (Data Loaders Guide §5) | Loading documents sends all extracted text to the embedding model. The Advanced (Unstructured) loader image also sends each extracted image to the loader's configured LLM to generate a searchable summary. Large loads produce sustained bursts of requests. |
| **Background tasks** | Backend Setup §11 → Summarization variables; §10 → Knowledge base index enrichment | Thread titles, conversation summaries, and nightly index enrichment make additional calls to the model mapped to the `fast` category. |

The Admin Console's Token Usage tab shows only part of this usage — see Part A §A.4.

### C.3 Which models and deployments share a quota

Copilot can use several models and deployments. Whether they share a rate limit depends on your configuration and on your provider's quota rules.

- **Model categories.** The orchestrator serves each request with the model mapped to its category — `fast`, `large`, `vision`, `code`, or `reasoning` — and each category can point to a different model or deployment (Backend Setup §11 → Model category overrides). The Spotfire client requests `fast` for intent detection and short helper tasks, `vision` for screenshot-based features, and leaves all other requests to the orchestrator default, `large`. Categories mapped to the same deployment share its limits. Separate deployments may still share a subscription-, project-, or region-level quota, depending on the provider.
- **Secondary model.** `SECONDARY_MODEL_PLUGIN_ENTRY_POINT` is required at startup but supports a deprecated internal feature and is not used by Spotfire clients at runtime (Backend Setup §4). It adds no load; set it to the same value as `MODEL_PLUGIN_ENTRY_POINT`.
- **Embeddings.** The orchestrator embeds each knowledge-base question with the model set by `EMBEDDINGS_PLUGIN_ENTRY_POINT`. The Data Loader has its own embedding configuration. If both use the same embedding deployment, document loads and live questions compete for the same limit.
- **Domain Agents (Agent Registry).** Agents do not hold LLM credentials. The Agent Registry relays their LLM and knowledge-base calls to the orchestrator, which forwards them to its configured models (Agent Registry Installation Guide). Domain Agent traffic therefore uses the orchestrator's deployments and quotas.
- **Ecosystem Agents (Agent Server).** These agents call models through the agent server's own model configuration — directly or through an LLM gateway (LLM Gateway Guide). They use whichever deployment that configuration points to, which may or may not be shared with the orchestrator.
- **Other applications.** Any other workload using the same deployment, API key, or regional quota draws on the same limits.

> **[REVIEW]** Confirm whether Domain Agent calls relayed through the orchestrator appear in Token Usage and count against the Agent Registry OAuth2 client's budget.

### C.4 Best practices

1. **Verify provider quotas for every deployment Copilot uses** — the models mapped to `fast`, `large`, and `vision`, the orchestrator and Data Loader embedding models, and any Ecosystem Agent models. Check per-deployment limits and any shared subscription, project, or regional quota in your provider's documentation. The Spotfire client does not set a maximum output length on its requests, so the model's default output limit applies; if your provider counts requested output tokens toward TPM, take this into account.
2. **Monitor representative usage.** During pilot and rollout, review your provider's monitoring for requests, tokens, and throttled (429) requests at busy times. Use the Admin Console Token Usage tab (Part A) to see which users and OAuth2 clients drive Copilot's share.
3. **Adjust capacity based on observed throttling.** If users see 429 errors at busy times, raise the affected deployment's limits, request a quota increase, or move a heavily used category or workload to its own deployment. After a change, confirm that throttled requests have dropped over a comparable busy period.
4. **Isolate document ingestion.** Run large loads outside business hours, or give the Data Loader its own embedding deployment, so loads do not throttle live knowledge-base questions.
5. **Tune Copilot settings before adding capacity.** Lower **RAG Top K** or **Message History Size** for user groups that do not need high values, and keep **Strip RAG Context from History** enabled.
6. **Control monthly spend separately.** Use token budgets (Part B) to cap monthly consumption per OAuth2 client; they do not protect against bursts.

### C.5 Troubleshooting rate-limit errors

| Symptom | Likely cause | What to do |
|---|---|---|
| HTTP 429 `rate_limit` at busy times. The Copilot panel shows *"I encountered an issue while processing your request"* with **Type: rate_limit** and *"Rate limit exceeded. Please wait N seconds before retrying"* | A model deployment reached its TPM or RPM limit | Wait for the `retry_after` period. Use provider monitoring to identify the throttled deployment, then raise its limits or move a category to a separate deployment (C.3, C.4). |
| HTTP 429 on knowledge-base questions while a document load is running | The Data Loader and the orchestrator share an embedding deployment | Load off-peak, or use a separate embedding deployment for the Data Loader. |
| Document load reports failed files, with rate-limit errors in the Data Loader logs | The load exceeded the embedding deployment's limits (or, for the Unstructured loader, the LLM deployment's). The loader retries rate-limit errors with backoff before giving up on a file. | Raise limits or load during quieter periods. Then reload only the failed documents with `drop_old=false`, or reload the whole collection with `drop_old=true` (Data Loaders Guide §9). |
| HTTP 429 although per-minute usage looks below the limit | The provider enforces limits over shorter intervals, an RPM limit was reached, a shared subscription or regional quota applies, or another application uses the same deployment | Review the provider's quota rules and other consumers of the deployment. |
| HTTP 429 in one long conversation only | A large prompt from accumulated history and retrieved context | Start a new conversation; keep **Strip RAG Context from History** enabled. |
| HTTP 429 when using an Ecosystem Agent | The agent server's model deployment or LLM gateway reached its limit | Check the agent server's model configuration and gateway limits (LLM Gateway Guide). |
| HTTP 503 `quota_exceeded` | The provider account's usage or billing quota is exhausted | Check your provider subscription and billing. |
| HTTP 422 `token_budget_exceeded`. The Copilot panel shows **Monthly token budget exhausted** | The OAuth2 client's Copilot monthly token budget is used up — **not** a provider limit | Raise or extend the budget (Part B). Increasing provider TPM does not help. |

---

## Reviewer checklist

- [x] ~~Confirm RAG Top K default sent by the 2.3.x client (A.2)~~ — verified: `5`
- [ ] Confirm `/stats/token-usage` is admin-only and fix Admin Console Guide §3 (A.3)
- [ ] Confirm which release first shipped token budgets (migrations `021`/`022`) and add the version to Part B
- [x] ~~Confirm how the Spotfire client displays budget warnings and 422 errors (B.4)~~ — verified; screenshots still needed
- [ ] Replace per-feature token estimates with measured values (B.6)
- [ ] Confirm whether relayed Domain Agent calls appear in Token Usage and count against the Agent Registry client's budget (A.4, C.3)
- [x] ~~Confirm which model category the Spotfire client requests per feature (C.3)~~ — verified: `fast` / `vision` / default `large`
- [x] ~~Confirm whether the Spotfire client sends `max_tokens` (C.4)~~ — verified: not sent
- [ ] Add screenshots: Token Usage per-client budget bar, Set budget dialog, Extend dialog, budget warning banner, budget-exhausted message
