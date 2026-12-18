(ldn_planning_process)=

# LDN Planning process diagrams

These diagrams explain the planning tools' inputs, decisions, and outputs.
For operating instructions, see the [planning tutorial](../training/ldnplanning.rst);
for interpretation, see the [feature guide](ldnplanning.rst).

## Overview: from setup inputs to optimized plans

The three panel sections take a user from raster inputs to an optimized plan.
Interventions, targets and objectives, value layers and exclusions define what
is planned.

```mermaid
flowchart TD
    Region["Choose region"] --> Prepare["1. Prepare inputs"]
    Prepare --> Design["2. Plan design"]
    Design --> Run["3. Run plan"]
    Run --> Results["Completed runs: maps and reports"]
```

The workflow goes from ARR eligibility and exclusions through target and
objective setting to allocation. A *target* sets at least or at most an amount;
an *objective* maximizes or minimizes a measure. Both can use area, a value
layer such as soil organic carbon, or an intervention outcome. Shared baseline, land-type, and
jurisdiction settings belong in **Prepare inputs**. Completed runs are
immutable, and setup edits do not change past outputs.

The **Plan setup** selector and settings button are at the top of the panel,
with the setup name directly below. Choose or create the setup before preparing
its inputs; changes are saved automatically.

## Shared intervention, target and objective scopes

Each intervention, target and objective has a compact summary row with map,
edit and delete actions. Use the final **Add intervention...** or **Add target
or objective...** row to create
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
lists. Saved areas can be renamed, while removal is disabled as long as a target,
objective or intervention references the area.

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
accounting. This is an optional preparation tool.

```mermaid
flowchart TD
    Inputs["Choose categorical rasters"] --> Combine["Combine classes into land types"]
    Combine --> Map["Inspect land-type map"]
    Map --> Use["Use for land-type reporting"]
```

Land types can be used in intervention, target and objective scopes, scenario breakdowns, or
observed counterbalancing. Keep their definitions consistent when comparing scenarios.
Assess gains and losses separately within each land type.

## Value layers: what targets and objectives can measure

A value layer gives every pixel a value per hectare. It is defined once per
plan in **Plan design > Value layers**, from a band of any
Trends.Earth dataset or from an imported raster or polygon dataset. Importing
a dataset preserves its values; the value layer states how to read them.

```mermaid
flowchart TD
    Data["Trends.Earth dataset or imported<br/>raster / polygon data"] --> Define["Define value layer"]
    Define --> Kind{"Values are"}
    Kind --> Amount["Amount per hectare<br/>(e.g. t C/ha)"]
    Kind --> Score["Score per hectare<br/>(unitless index)"]
    Kind --> Classes["Categories with a value<br/>per hectare"]
    Amount --> Goal["Use in targets and objectives"]
    Score --> Goal
    Classes --> Goal
```

For categories, such as land-cover classes, the dialog lists every class,
using the band's stored legend for land cover, and each class gets a value per
hectare. Classes can also be marked **No data**. The optimizer multiplies values
by pixel area, so target and objective totals are in the layer's unit (for example t C).

Pixels where a value layer used by a target or objective has no data are
**ineligible** for every intervention: a target is never met, and an objective
never maximized, on land whose value is unknown. The run report gives the area
removed this way. Value layers that no target or objective uses do not affect
the plan.

## Exclusions

**Exclusions** remove areas or land-cover classes, such as protected areas or
urban land, from the whole plan. They apply to every intervention, target and objective.
Excluded land is not eligible, so targets in "% of eligible area" leave it out;
targets in "% of selected area" still include it in the region's area.

## Interventions, targets, objectives and optimizer

Interventions identify an action, eligible ARR classes and land types,
effectiveness, and relative cost per km². Targets and objectives define what is
measured (area, a value layer, or an intervention outcome), the direction,
the scope, and the accounting method for one or more interventions. An
outcome totals the expected responses entered per treated hectare for the
selected interventions:

| Direction | Kind | Example |
| --- | --- | --- |
| At least | Target | At least 2,000 km² of effective Reverse treatment in a region |
| At most | Target | Treat at most 30% of eligible forest |
| Maximize | Objective | Capture as much soil organic carbon as possible |
| Minimize | Objective | Treat as little erosion-prone land as possible |

The **Run mode** decides how targets and objectives are traded:

| Run mode | Targets | Order of optimization | Budget |
| --- | --- | --- | --- |
| Meet all targets at lowest cost (default) | Must be met | Cost, then objectives | None |
| Most benefit | Must be met | Objectives, then cost | Optional |
| Best progress toward targets within a budget | At-most targets are hard; at-least targets may fall short | Weighted relative shortfall, then objectives, then cost | Required |

*Most benefit* needs at least one objective. Use an at-most target or a budget
to limit treatment. In best-progress mode, the LP uses the best shortfall
result as a constraint when optimizing the objectives and then minimizing
cost. The report shows any unspent budget after whole-pixel allocation.

With two or more objectives, choose how they combine:

- **Weighted sum**: each objective is scaled by its best achievable value, so
  objectives in different units are comparable, and the weights set their relative
  importance.
- **In listed order**: objectives are optimized in the numbered order of the
  **Objectives** table, each kept within the **objective tolerance** (default 0.1%)
  of its best before the next is considered. Use the arrows in the table to
  reorder them.

```mermaid
flowchart TD
    ARR["ARR eligibility"] --> Units["Derive raster-based planning units"]
    Exclusions["Plan exclusions and<br/>value-layer nodata"] --> Units
    Values["Value layers"] --> Units
    Goal["Interventions, targets and objectives"] --> Model["Build allocation model"]
    Units --> Model
    Cost["Relative cost / optional per-intervention cost rasters"] --> Model
    Model --> Solve["Solve the grouped linear program with HiGHS"]
    Solve --> Spatial["Place treatment and optionally refine for compactness"]
    Spatial --> Allocation["Allocate whole raster pixels"]
    Allocation --> BAU["Evaluate allocation against BAU"]
    BAU --> Results["Map, target and objective diagnostics,<br/>and report"]
```

Planning units are derived from the raster grid with an automatic target of
about 500,000 cells. **Planning unit size** in **Run settings** overrides that
target with an approximate cell side length in kilometres, rounded to whole
input pixels. The grid can be refined within some small area targets. Cells
are split by scope and then into strata by ARR class, land type, value, risk
and effectiveness classes, and cost and effectiveness data availability. Value classes
are quantile classes of each used value layer. Set **Value classes** in each
value-layer editor (default 32 each); adding layers never reduces these
counts. The model uses each class's exact value total, and the
pixel writer uses pixel-level values within a class. The LP groups matching
strata across the landscape and allocates an eligible treatment area to each
intervention within each group.

More classes give finer choices but can create more combinations across layers.
The separate advanced **Maximum planning strata** guard (default 2,000,000)
checks the actual strata identified in the raster. Exceeding it stops the
run before stratum summaries and model construction. Reduce class counts,
use a coarser grid, or raise the limit if enough memory is available.
**Loss-risk classes** controls the optional loss-probability raster binning
(default 32), and each value layer has an independent class count.

Each intervention may have its own cost raster of per-pixel multipliers of its
relative cost, and an effectiveness raster with 0–1 effectiveness multipliers.
The model groups the area-weighted stratum cost averages using **Cost classes**
(default 32). **Effectiveness classes** (default 32) distinguish spatial
effectiveness within planning units. If either configured raster is missing
data at a pixel, that pixel is ineligible for the associated intervention.

### Compactness and connectivity

**Prefer compact intervention areas** is checked by default. It favors fewer,
larger treated patches while keeping targets and hard constraints in force.
Uncheck it to skip compactness, for example during a quicker trial run.

The collapsed **Advanced compactness settings** group is disabled when the
checkbox is off. Its defaults are **Automatic** balance, a **10%** maximum
cost-or-benefit loss, neutral affinity between different interventions, and an
**Automatic** time limit. Choose **More efficient** to give up less cost or
benefit, or **More compact** to favor larger patches. The loss limit
can be adjusted from 0 to 50%; it caps the change relative to the best
non-compact plan and does not relax target shortfall. **Intervention-pair
affinity** controls how different actions' shared boundaries affect the
compactness score. Same-action adjacency remains favored. Weights range from
-1 (add the maximum penalty) through 0 (leave the edge penalty unchanged) to
1 (cancel the shared-edge penalty) and are symmetric. The automatic time limit gives compactness up to 180 seconds from
the remaining optimization budget. **Restore defaults** resets the checkbox
and compactness settings. The report summarizes the compactness trade-off
and changes in boundary and patch statistics.

**Search effort** defaults to **Balanced**. If all eligible area-intervention
pairs fit below the 100,000-candidate safety limit, the MILP searches all pairs.
Above that limit, Balanced searches a one-neighbor ring around the feasible
greedy/tie-rule allocation; **Thorough** searches up to two rings. Both
can change the placement and quantities of eligible interventions inside
their candidate models.
**Fast** uses the greedy/tie-rule placement without a MILP. **Full** requests all
eligible pairs and is skipped if the estimate exceeds the safety limit. The
report identifies the search scope and applies any solver gap only to that
model. Targets, budgets and limits remain in force.

**Optimization time budget (seconds)** defaults to 600. Solver stages receive
time from the remaining budget; synchronous model construction and loading
can overrun it. The job also includes raster preparation, allocation writing,
BAU evaluation and report generation. The report separates setup, solver and
allocation timings.

**Solver threads** is **Automatic** by default and controls HiGHS when using
the highspy backend. **Parallel analysis tasks** controls independent work
such as class binning and scenario evaluation. It defaults to one worker.

Compactness scores shared edges. Assess paths and functional connectivity
separately. To prioritize locations using an external connectivity-importance
surface, add it as a value layer with a maximize objective.

### Example: most soil carbon on 30% of forest

1. Add a value layer **Soil organic carbon** (amount per hectare, unit t C).
2. Add an intervention scoped to the forest land-cover class.
3. Add a target: **Area**, **At most**, 30 **% of eligible area**, scoped to forest.
4. Add an objective: **Value: Soil organic carbon**, **Maximize**, scoped to forest.
5. Optionally exclude protected areas, choose **Most benefit**, and run.

The optimizer seeks a high-carbon allocation subject to the 30% cap.
Class resolution, whole-pixel placement, and compactness settings can affect
the area selected and the carbon total. Check achieved values on the written
map in the report. The same run evaluates the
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
