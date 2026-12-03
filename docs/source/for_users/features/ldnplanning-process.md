(ldn_planning_process)=

# LDN Planning process diagrams

These diagrams explain the planning tools' inputs, decisions, and outputs.
For operating instructions, see the [planning tutorial](../training/ldnplanning.rst);
for interpretation, see the [feature guide](ldnplanning.rst).

## Overview: from setup inputs to scenarios

The five panel sections describe a flexible planning journey. Priority layers
and selection are optional when a scenario uses spatial targets alone. A
scenario uses ARR's SDG input, a baseline indicator, and a target year; land
types and jurisdictions are optional.

```mermaid
flowchart TD
    Region["Choose region"] --> Prepare["1. Prepare inputs"]
    Prepare --> Rank["2. Select priority layers (optional)"]
    Rank --> Select["3. Select priority pixels (optional)"]
    Select --> Targets["4. Spatial targets"]
    Prepare -->|Skip priorities| Targets
    Targets --> Scenario["5. Scenario setup and run"]
    Scenario --> Results["Completed runs: inspect maps and reports"]
```

**Priority layers** show relative priority within each ARR class. A priority
selection applies score thresholds or area limits to those layers. **Spatial
targets** are polygons that define where interventions may occur and carry
intervention and effectiveness attributes. Each run creates a saved result and
preserves earlier analyses.

The decision sequence is **ARR eligibility → within-class priority → selected
priority pixels → spatial targets and expected effectiveness**. Priority
ranking and selection can be skipped when using spatial targets alone.
Skipped priority steps show **Optional**, not a review warning. Disclosure
arrows only hide or show controls; collapsing never disables an input or changes
a section's title. Shared baseline, land-type and jurisdiction settings belong
in **Prepare inputs**, before the tools that consume them.

## Prepare inputs: classify Avoid / Reduce / Reverse

ARR identifies where each response is eligible. The status band's metadata
determines its encoding. Optional risk and productivity inputs inform the
classification; the assignment-reason band records the basis for each assignment.

```mermaid
flowchart TD
    Status["SDG 15.3.1 data"] --> Classify["Classify land"]
    Optional["Optional risk and<br/>productivity inputs"] --> Classify
    Classify --> Map["Avoid / Reduce / Reverse map"]
    Map --> Review["Inspect map and assignment reasons"]
```

The overall SDG 15.3.1 status is assessed first. Overall degraded pixels are
Reverse regardless of the optional datasets. For pixels that are not degraded
overall:

- When neither a Land Productivity Dynamics (LPD) layer nor a custom risk
  raster is supplied, valid pixels default to Avoid.
- When an LPD layer is supplied, class 3 ("stable but stressed") is an
  early-warning at-risk signal and is assigned to Reduce.
- When a custom risk raster is supplied, values above the selected threshold
  are assigned to Reduce.
- When both inputs are supplied, a pixel can be Reduce from either signal,
  but both supplied inputs must have valid values. A missing value in any
  supplied optional input leaves a non-degraded pixel unclassified.
- Valid non-degraded pixels with no at-risk signal are assigned to Avoid.

Assess local risk separately when no optional risk or productivity input is
supplied. The assignment-reason band distinguishes these default and at-risk
assignments from missing-input cases.

## Prepare inputs: define land types

Land types group land with similar potential for reporting and like-for-like
accounting. This is an optional preparation tool, independent of ranking.

```mermaid
flowchart TD
    Inputs["Choose categorical rasters"] --> Combine["Combine classes into land types"]
    Combine --> Map["Inspect land-type map"]
    Map --> Use["Use for land-type reporting"]
```

Land types can be used in ranking and scenario breakdowns or observed
counterbalancing. Keep their definitions consistent when comparing scenarios.
Assess gains and losses separately within each land type.

## Prepare ranking criteria: import inputs and save priorities

Importing a dataset preserves its values; a priority separately defines how
those values express a planning preference. Saved priorities can be reused and
edited.

```mermaid
flowchart TD
    File["Raster or polygon data"] --> Import["Import planning input"]
    Import --> Priority["Choose or create a priority"]
    Priority --> Criterion["Add criterion to a ranking"]
```

Priorities describe preferences for continuous values or scores for categories.
For land cover, the selected band's stored legend supplies the class names,
colors, and codes. No criteria are added by default. In a categorical
criterion, every valid category receives a score: categories without a custom
score default to zero, the lowest preference for that criterion. The category
still contributes to the overall ranking along with other criteria. Excluding
a category is different: its locations get priority zero, are flagged as
excluded, and cannot be selected at any threshold or area limit. Missing input
values remain unscored because there is no value to score.

## Select priority layers

ARR determines which response applies at each location. Ranking combines the
planner's criteria **within each response class**. ARR classes stay fixed
during ranking, and score comparisons apply within each class. Criterion
weights are normalized as relative shares; only their ratios affect the
combined score.

```mermaid
flowchart TD
    ARR["ARR eligibility map"] --> Rank["Rank locations within each class"]
    Criteria["Scoring preferences and relative importance"] --> Rank
    Rank --> Scores["Priority and coverage maps"]
    Scores --> Review["Inspect scores and coverage"]
```

Classes lacking criteria and pixels with missing required inputs remain
unscored. Coverage distinguishes eligible-but-unscored locations from scored
locations and exclusions. Compare scores within the same ARR class and review
the criteria and weights when comparing different runs. Changing the setup's
ARR input requires reviewing or revising earlier rankings.

## Select priority pixels

Selection turns priority scores into a pixel mask. Sampled estimates help
choose settings; the completed calculation supplies actual selected areas.

```mermaid
flowchart TD
    Ranking["Priority layers"] --> Settings["Set per-class selection limits"]
    Settings --> Selection["Create priority selection"]
    Selection --> Review["Review map and selected areas"]
```

For each class, choose a minimum score or maximum area. Area-limited selection
resolves ties deterministically and adds whole pixels that fit within the
specified limit. The resulting priority selection ranks pixels; it does not
define intervention locations or effectiveness. When spatial targets are
loaded in a scenario, these selection settings are reapplied only to pixels
inside the union of the spatial-target polygons.

## Spatial targets and scenario setup

Spatial targets are the only scenario control for intervention locations,
types, and effectiveness. Select a saved target layer or draw/import polygons,
review the loaded targets, and remove them when needed. A scenario also needs
the setup's ARR classification, a baseline indicator, and a projection year.
The ARR input supplies the BAU rate; it also supplies the baseline when it is a
baseline indicator. A status input requires its matching baseline indicator.

```mermaid
flowchart TD
    Priority["Optional priority selection settings"] --> Targets["Rank only within spatial targets"]
    Polygons["Spatial targets: interventions and effectiveness"] --> Targets
    Targets --> Setup["Complete scenario setup"]
    Setup --> Run["Run scenario"]
    Run --> Results["Completed runs: maps and reports"]
```

Priority selections and spatial targets combine as follows:

- **Spatial targets only:** apply the polygons' interventions and
  effectiveness to matching ARR-class pixels inside each polygon.
- **Priority selection and spatial targets:** rank/select pixels only inside
  the target polygons. Thresholds and area limits apply to pixels in the
  polygon union, separately per ARR class. Polygon attributes remain
  authoritative; only selected pixels matching the polygon's ARR class are
  treated, and pixels outside target geometry are never treated.
- **Priority selection only:** without spatial targets, no intervention is
  defined, so the scenario has no intervention targets.
- **Neither:** the scenario has no intervention targets.

The last two combinations display **No spatial targets**. Readiness is evaluated
from the current setup, not from a previously completed run. Stale selections
only block a scenario if it uses them.

Effectiveness represents an assumed fraction of intervention success. Loading
spatial targets takes a snapshot of live QGIS edits while leaving them
uncommitted. Choosing a saved layer or importing a file loads it directly;
choosing a layer again refreshes its snapshot. Replacing loaded targets requires
confirmation; cancelling retains the previous targets. Priority-layer
settings and setup inputs are checked before execution. Each named scenario
stores its own complete planning-panel selections and projection context. Use
**Active setup** selector and **Setup actions** near the end of **Scenario setup
and run** to switch setups, start a new setup, save to JSON, or load a file as a
new setup. Enter **Setup name** beside these controls; it also names scenario
runs. No separate project is needed. These operations cover all steps, not
only targets. Edits persist
automatically, incomplete setups can be saved, and loading never executes a
calculation. Files contain dataset references, not raster copies; unavailable
inputs must be restored or replaced if the run uses them.

Results distinguish expected restoration gains from expected avoided losses
and include a business-as-usual (BAU) projection. Avoided losses are upper-bound
estimates, and the aggregate comparison needs land-type review for
like-for-like assessment. **Completed runs** is a separate, initially collapsed
results browser after Run, with one picker ordered newest first. **Open map**
and **Open report** leave setup inputs unchanged. **Create setup from this run...**
explicitly copies a run's settings into a new editable setup.

## Compare scenario alternatives

In **Completed runs**, **Use as comparison reference** selects a run for
comparison without executing anything. The reference appears in **Scenario
setup and run** and can be cleared there. **Run scenario** then compares the
current setup against that reference, preserving previously completed results.

```mermaid
flowchart TD
    Reference["Saved reference scenario"] --> Run["Check compatibility and run"]
    Scenario["Current scenario setup"] --> Run
    Run --> Compare["Inspect projected differences"]
```

Comparisons require matching area, input paths and checksums, years, and
breakdowns. Missing provenance blocks comparison. Differences describe
projected effects.

## Independent tool: degradation hotspots

Hotspots rank geographic zones by observed degradation fraction. This independent
analysis can complement ARR-based intervention ranking and scenarios.

```mermaid
flowchart TD
    Status["SDG land condition"] --> Rank["Rank zones by degraded fraction"]
    Zones["Administrative units, polygons,<br/>or a grid"] --> Rank
    Rank --> Result["Inspect hotspot map and report"]
```

The hotspot analysis uses the full status raster extent and the supplied zones.
Choose inputs that cover the intended analysis area. Rank 1 has the highest
degraded fraction.

## Independent tool: observed counterbalancing

Observed counterbalancing uses measured status changes. Scenario results
provide a separate view of projected intervention benefits.

```mermaid
flowchart TD
    Status["Observed status changes"] --> Balance["Compare gains and losses<br/>within each land type"]
    Types["Land-type definitions"] --> Balance
    Balance --> Report["Inspect counterbalancing report"]
```

Assess gains and losses within each land type. Scenario expected gains and
avoided losses describe possible future effects.
