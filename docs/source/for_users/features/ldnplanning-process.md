(ldn_planning_process)=

# LDN Planning process diagrams

These diagrams explain the planning tools' inputs, decisions, and outputs.
For operating instructions, see the [planning tutorial](../training/ldnplanning.rst);
for interpretation, see the [feature guide](ldnplanning.rst).

## Overview: from setup inputs to optimized plans

The four panel sections take a user from raster inputs to an optimized plan.
Priority layers are optional; interventions and goals define what is planned.

```mermaid
flowchart TD
    Region["Choose region"] --> Prepare["1. Prepare inputs"]
    Prepare --> Rank["2. Optional priority layers"]
    Prepare --> Design["3. Interventions and goals"]
    Rank --> Design
    Design --> Run["4. Optimize and run plan"]
    Run --> Results["Completed runs: maps and reports"]
```

The workflow is **ARR eligibility → goal constraints → minimum-cost
allocation → priority tie-break**. Goals replace spatial targets, and the
optimizer replaces manual priority-pixel selection. Priority layers express
preferences only among allocations tied on the objective; they do not define
intervention locations or increase costs. Shared baseline, land-type, and
jurisdiction settings belong in **Prepare inputs**. Completed runs are
immutable, and setup edits do not change past outputs.

The **Plan setup** selector and settings button are at the top of the panel,
with the setup name directly below. Choose or create the setup before preparing
its inputs; changes are saved automatically.

## Shared intervention and goal scopes

Each intervention and goal has a compact summary row with map, edit and delete
actions. Use the final **Add intervention...** or **Add goal...** row to create
a record. The edit action opens a resizable dialog; only **Save** commits edits.
Within it, **Choose areas and filters...** opens the **Applies to** editor.
Areas, land types and land-cover classes use searchable, scrollable tables in
separate tabs. Country-level administrative setup areas automatically offer
their ADM1 units. Selected regions are
combined as a union; land-type and optional land-cover class selections are
intersected with that area. Users choose readable labels rather than entering
codes. Areas can be drawn on the map, imported from a polygon file, selected
from project layers, or added as administrative units. Imported polygons are
copied into the setup, so it does not depend on the source file; an optional
ID field lets a later import of an updated file replace the matching areas.
Areas are listed alphabetically and land-cover classes show their legend
colours. Land-type choices update as soon as a land-type result is selected.
The **Show on map** button previews the exact eligible pixels
on the ARR grid, reports their area, and clears temporary preview data when the
scope or setup changes. Search fields filter long area, land-type, and land-cover
lists. Saved areas can be renamed, while removal is disabled as long as a goal
or intervention references the area.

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
excluded, and cannot be allocated to an intervention. Missing input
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

## Interventions, goals, and optimizer

Interventions identify an action, eligible ARR classes and land types,
effectiveness, and relative cost per km². Goals define the amount, region,
direction, and accounting method for one or more interventions. For example,
a goal can request at least 2,000 km² of effective Reverse treatment in a
selected region.

The default objective meets every goal at minimum cost. The alternative,
**Best progress within a budget**, minimizes weighted shortfall, then cost.
Priority preferences resolve remaining ties without extra spending. With no
priority layer, equivalent solutions use a deterministic tie order.

```mermaid
flowchart TD
    ARR["ARR eligibility"] --> Units["Derive raster-based planning units"]
    Goal["Interventions and goals"] --> Model["Build allocation model"]
    Priority["Optional within-class priority"] --> Model
    Units --> Model
    Cost["Relative cost / optional cost raster"] --> Model
    Model --> Solve["Solve with open-source HiGHS"]
    Solve --> Allocation["Allocate whole raster pixels"]
    Allocation --> BAU["Evaluate allocation against BAU"]
    BAU --> Results["Map, goal diagnostics, and report"]
```

Planning units are automatically derived from the raster grid with a target of
about 500,000 cells. Blocks are split at goal and jurisdiction boundaries and
where ARR class, land type, priority band, risk, or cost differs. This gives
the solver regional and local choices without making an entire administrative
level-1 polygon one unit or creating one variable per pixel.

Priority scores are reduced to terciles within each ARR class. The optimizer
does not compare raw scores across classes. For the minimum-cost objective,
cost is fixed at its optimum before priority is considered. Under a budget,
weighted shortfall and then cost are fixed before the priority tie-break.

The run allocates whole pixels and reports any difference between fractional
optimization amounts and realizable pixel totals. The same run evaluates the
allocation against BAU. This projection depends on data and effectiveness
assumptions; it is not an observed assessment. **Completed runs** opens the
allocation map and report. **Copy completed run to new setup...** copies settings
to a new editable setup from that run; JSON setup files contain references and settings,
not raster data.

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
