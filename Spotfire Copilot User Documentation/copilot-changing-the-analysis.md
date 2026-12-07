# Changing the analysis with Copilot

Copilot can create visualizations and change your analysis for you. Describe the result you want; Copilot makes the change with its tools and then reads it back to confirm.

## Before you start: editing mode

To change the analysis, it must be in editing mode, which requires the appropriate Spotfire license. In viewing mode, Copilot can still read the analysis, answer questions, mark rows and set filters, but it cannot create or change visualizations or other parts of the analysis. Switch to editing mode and ask again.

## Create a visualization

Ask for the chart you want, for example "Create a line chart of revenue by month" or "Add a scatter plot of price against quantity, colored by category". Copilot checks the available tables, columns and chart types, then adds the visualization to the active page. Ask "and explain what it shows" to get a description of the new chart in the same answer.

## Change a visualization or the analysis

You can ask for changes such as:

- "Use a logarithmic y-axis on the scatter plot."
- "Hide the legend."
- "Rename this chart to Monthly revenue."
- "Add a page called Details and put a table of open orders on it."

Copilot reads the current settings first. If a setting already has the value you asked for, it says so rather than reporting a change. When it does not know a setting's name, it tries the most likely one and corrects itself from the error.

## Changes are applied immediately

There is no approval step: each change is applied as soon as Copilot makes it. When Copilot proposes several changes and you reply "yes" or "do all of these", it makes them one at a time and confirms each. At the end of its answer, Copilot lists what it changed.

## Undo a change

Use Spotfire's Undo to revert Copilot's changes. On Spotfire 14.6 and later, the chart and document changes Copilot makes while answering one message are grouped, so a single Undo reverts them together.

Marking and filtering change your view of the data. To go back, ask Copilot to clear the marking or reset the filters, or change them yourself.

## Related topics

- [**Asking questions about your data**](copilot-asking-about-data.md)
- [**Referring to parts of the analysis with #**](copilot-context-references.md)
- [**Tips and limitations**](copilot-tips-and-limits.md)
