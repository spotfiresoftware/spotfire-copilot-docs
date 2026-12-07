# Tips and limitations

These tips help you get better answers from Copilot, and the limitations help you judge when to check its work.

## Get better answers

- **Be specific.** Name the table, column, page or visualization and the result you want: "Show total Sales by Region as a bar chart on this page" works better than "Make a chart".
- **Point at things with #.** Referring to a page, visualization, table or column removes guesswork about what you mean. See [**Referring to parts of the analysis with #**](copilot-context-references.md).
- **Pick sources with @.** When the answer is in your organization's documents, select the knowledge bases to search. See [**Searching knowledge bases with @**](copilot-knowledge-bases.md).
- **Say whether filters matter.** Say "with the current filters" or "across all data" when it makes a difference.
- **Build step by step.** Ask a question, check the answer, then refine it with a follow-up.
- **Start a new conversation when you change topic.** See [**Managing conversations**](copilot-conversations.md).

## Check the answers

Copilot uses an AI model, and AI can be wrong. Copilot reads your data with tools rather than guessing, but it can still misunderstand a question or pick the wrong column.

- Open the activity line under an answer to see which tools ran and whether any failed.
- Check important figures against the analysis before you rely on them.
- Review changes Copilot made, and use Undo if you do not want them.
- For how-to answers, follow the citation links to the documentation.

## Limitations

- **Editing mode.** Copilot creates and modifies visualizations only when the analysis is in editing mode, which requires the appropriate Spotfire license. It can filter and mark in either mode.
- **Data in the analysis.** Copilot's data queries run on the data loaded into the analysis. It cannot load more data from a data source to answer a question.
- **Steps per answer.** Copilot can take a limited number of steps for one message. For very large requests, split the work into smaller messages.
- **Large analyses.** With each message, Copilot gets a summary of the analysis that lists a limited number of pages, tables and visualizations on the current page. It can look up the rest with its tools, but referring to items with # helps.
- **Long conversations.** In a long conversation, Copilot may no longer have the details of older tool results and images. It looks again when it needs them.
- **Usage budget.** Your organization can limit how much Copilot is used. When your budget is nearly used up, a message appears in the panel; contact your administrator if you need more capacity.
- **What is available to you.** Your administrator decides which knowledge bases, agents and connected services you can use.

## Related topics

- [**Asking questions about your data**](copilot-asking-about-data.md)
- [**Changing the analysis with Copilot**](copilot-changing-the-analysis.md)
- [**Documentation answers and citations**](copilot-documentation-and-citations.md)
