# Asking questions about your data

Ask Copilot about your data the way you would ask a colleague. Copilot looks at the open analysis with its tools before it answers, so its answers come from your actual tables, charts and values.

## What Copilot can look at

- Data tables and their columns
- Pages and the visualizations on them, including their settings and the data they plot
- Filters, markings and document properties

On recent Spotfire versions Copilot can also render a page or visualization to see what it shows.

## Ask a data question

Ask for a number, a ranking, a comparison or a breakdown, for example:

- "How many customers ordered more than twice last year?"
- "Which region has the highest average margin?"
- "Compare revenue by quarter for the two largest product lines."

For calculations, Copilot writes and runs a query against the data tables in the analysis and answers from the result. For questions about the data you have filtered, it respects your current filtering unless you ask otherwise; say "ignore filters" or "all rows" to include everything.

When the rows repeat something such as a customer or patient, Copilot counts distinct ids rather than rows. Before it compares a text column with a value, it reads the column's actual values, so it uses the codes stored in your data.

## Explain a page or chart

Ask "Explain this page", "What does this chart show?" or "How could this page be improved?". Copilot inspects every visual on the page and the columns they use, then describes values, trends and outliers, and points out empty or broken visuals. To explain a particular chart or page, name it or refer to it with **#**; see [**Referring to parts of the analysis with #**](copilot-context-references.md).

## Mark rows and filter

Copilot can change what you see:

- "Mark the rows where Sex is F."
- "Show only the West region."
- "Clear the marking."
- "Reset all filters."

These changes take effect immediately and work in viewing mode as well as editing mode. Copilot reports what happened, such as how many rows it marked.

## When Copilot cannot answer

If a tool fails or no tool can do what you asked, Copilot says so instead of inventing a result. Rephrase the question, name the table or column you mean, or refer to it with **#**.

## Related topics

- [**Changing the analysis with Copilot**](copilot-changing-the-analysis.md)
- [**Referring to parts of the analysis with #**](copilot-context-references.md)
- [**Tips and limitations**](copilot-tips-and-limits.md)
