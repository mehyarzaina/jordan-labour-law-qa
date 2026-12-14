# Azure setup checklist

Create everything in **one resource group** and **one region**. Use one region so the
services sit close together, and so you can delete everything at the end by deleting the group.

> Checked against Microsoft Learn in December 2026. Model and region availability changes,
> so confirm each choice in the portal when you create it.

## 0. Before you start

- [ ] Azure subscription (a free account or Azure for Students works).
- [ ] Pick a region. **Recommended: Sweden Central** (or East US 2 as a backup).
  - Both host Document Intelligence, Azure OpenAI and AI Search.
  - Both are listed for `gpt-4.1-mini` and `text-embedding-3-small` as *Global Standard* deployments.
  - Check: [model region table](https://learn.microsoft.com/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure-region-availability).

## 1. Resource group

- [ ] Portal > **Resource groups** > Create
  - Name: `rg-labourlaw-qa`
  - Region: the region from step 0

## 2. Budget alert ($5)

- [ ] Portal > **Cost Management** > **Budgets** > Add
  - Scope: your subscription
  - Amount: **$5**, reset period: Monthly
  - Alert conditions: Actual cost at 50%, 80%, 100%; your email as recipient

> A budget **only sends emails**. It does **not** stop spending. If you get an alert, look at
> Cost Management > Cost analysis to see which resource is billing.

## 3. Azure AI Search (FREE)

- [ ] Portal > Create a resource > **Azure AI Search**
  - Resource group: `rg-labourlaw-qa`, same region
  - Name: e.g. `srch-labourlaw-<yourinitials>` (must be globally unique)
  - **Pricing tier: Free**. Click "Change Pricing Tier" and select **Free**. The default is Basic, which bills.
- [ ] You can have only **one Free search service per subscription**.
- [ ] Free limits: 50 MB of storage and 3 indexes. That is more than enough for one law.
- [ ] Copy: **Overview > Url** → `AZURE_SEARCH_ENDPOINT`; **Keys > Primary admin key** → `AZURE_SEARCH_KEY`.

## 4. Azure AI Document Intelligence

- [ ] Portal > Create a resource > **Document Intelligence**
  - Same resource group and region
  - Pricing tier: **Free F0** for now
- [ ] **Know this limit:** F0 only analyzes the **first 2 pages of each request**. It gives
  500 free pages per month. A full law PDF will need one of the two options below; we choose in step 2:
  1. Switch the resource to **S0**. The layout model costs about $10 per 1,000 pages,
     so a 100-page law costs about $1. You can change the tier later under the resource's *Pricing tier*.
  2. Stay on F0 and send the PDF two pages at a time. This stays free but is slower and more code.
- [ ] Copy: **Keys and Endpoint** → `AZURE_DOCINTEL_ENDPOINT` and `AZURE_DOCINTEL_KEY`.

## 5. Azure OpenAI (billed per token, no free tier)

- [ ] Portal > Create a resource > **Azure OpenAI**
  - Same resource group and region; pricing tier: Standard S0 (pay per token, no monthly fee)
  - The portal may suggest an **Azure AI Foundry** resource instead. That also works; the
    endpoint just looks different. Always copy it from *Keys and Endpoint*.
- [ ] Open the **Foundry portal** (button on the resource) > Deployments > Deploy model:
  - Embedding model: **`text-embedding-3-small`**, deployment type *Global Standard*
  - Chat model: **`gpt-4.1-mini`**, deployment type *Global Standard*
  - If either isn't offered, pick the nearest current "small" embedding / "mini" chat model
    and tell me which one you used.
  - Set a low tokens-per-minute limit (e.g. 10K–30K) on each deployment as a second safety net.
- [ ] Copy: **Keys and Endpoint** → `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_KEY`.
- [ ] Copy the **deployment names** you typed, which may differ from the model names, into
  `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` and `AZURE_OPENAI_CHAT_DEPLOYMENT`.

## 6. Check the keys

```powershell
Copy-Item .env.example .env   # then fill in the values
python -m scripts.check_services --skip-openai   # free checks only
python -m scripts.check_services                 # adds 2 tiny OpenAI calls (< $0.01)
```

Every line should say `[PASS]`. A `[FAIL]` line says what to fix (key, endpoint or deployment name).

## Cleanup when the project is done

Delete the resource group `rg-labourlaw-qa`. That removes every resource in it and stops all billing.
