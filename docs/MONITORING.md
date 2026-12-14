# Monitoring and plant guide

## Follow a reading

Select equipment on Overview or Plant. **Why?** opens a read-only guide for the selected machine. **View trend** pins its main signal alongside the saved readings. For example, the transformer opens its top-oil temperature. The link format is `#/trends/gt_top_oil_c`. Only a tag in the simulator catalogue can be pinned.

Choose readings in **Monitoring**. Move the pointer across a chart or focus the chart group and use the left and right arrow keys. Shift moves up to ten recorded samples. The cursor marks the same simulation time across all plots. **Show table** includes the chart readings and supplied setpoints. Select an event or table time to inspect it. A time between samples has no measured value. Escape clears the cursor. The timeline includes trips, alarms and sequence changes among the latest 200 events before the selected end time. Timing alone cannot establish cause.

**Hold window** freezes the history cutoff while the plant keeps running. **Custom** accepts a start and end in minutes since this simulator run began, up to 24 hours apart. **Live** returns to the moving window. The persistent alarm banner always monitors the current run, including while reviewing past samples.

The read-only routes `GET /sim/series` and `GET /sim/events` accept an optional finite nonnegative `until_s` in simulated seconds. Without it, existing clients keep the live view. History is limited to retained samples in the current run. The simulator stores a sample every 10 simulated seconds and keeps up to 50,000 across runs. Monitoring requests at most 1,000 points per group. Isolated dots and gaps indicate skipped, absent or unverified readings. Shorten the window for more detail.

## Ask a question

Open **Ask the plant** on Overview or under AI Insights. Try “What does the turbine do?”, “Transformer readings”, “Generator alarms”, “Net export” or “Transformer losses”. The guide matches supported phrases and aliases locally. Free text stays in the browser. It cannot issue commands or infer a leak from a meter discrepancy. Live answers require a current simulator snapshot. A stale export meter withholds readings that depend on it. Explore definitions with the inline information buttons in Explorer or **More tools / Glossary** in either mode.

## Check a forecast

**Forecasts** shows the two-minute average at forecast origin, the source at each horizon, and mean absolute errors for completed predictions against persistence. A lower error is better. Persistence carries the latest observation forward. A stopped model, old prediction or mismatched run cannot supply a current forecast. The [600 MW benchmark](MODEL_CARD_unit1_forecast.md) is a separate historical comparison.
