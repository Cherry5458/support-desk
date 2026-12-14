# AI usage

I am Charitha. Claude Code (Anthropic) and I generated this project together.

Claude Code wrote the code, policy, scenarios, diagrams and documentation. I picked the
track, chose OpenAI GPT-6 Luna as the model inside the product, and asked for the features,
tests and documents.

## Where the coding agent was wrong, and how it was caught

1. The offline reader asked "why?" when a customer only said they wanted to return an item.
   Caught by the dev evaluation (113/114).
2. A test helper gave two parameters the same name. Caught by pytest.
3. The offline reader scored 100% on the wording it was built against and 47% on new wording.
   Caught by the sealed set; the dev score had overstated it.
4. The model alone, given the policy, missed return-window extensions and once paid a refund
   that needed approval. Caught by the evaluation; this is why code decides.
