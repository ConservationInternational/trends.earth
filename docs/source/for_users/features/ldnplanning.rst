.. _background_ldn_planning:

Land Degradation Neutrality Planning
====================================

Background
----------

Land Degradation Neutrality (LDN) aims to maintain or enhance the amount and
quality of land-based natural capital. Planning for LDN considers the response
hierarchy of **Avoid**, **Reduce**, and **Reverse**: protect land from
degradation, reduce ongoing degradation, and reverse degradation on degraded land.

The experimental LDN Planning tools in Trends.Earth combine SDG 15.3.1 data,
planner-defined interventions, targets and objectives, and an open-source
optimizer to identify candidate allocations. The **LDN Planning** tab, after
**Datasets** and before **News**, groups work into **Prepare inputs**,
**Plan design**, and **Run plan**. Targets and objectives replace
hand-drawn target areas, and the optimizer replaces manual pixel
selection. Targets and objectives can measure treated area or the total of
a **value layer**, such as soil organic carbon, so a plan can, for example,
treat the 30% of forest that holds the most carbon. A completed plan includes an allocation
map, optimization diagnostics, and a BAU comparison. **Completed runs** opens
maps and reports without changing the active setup.

ARR classification, land-type definition, and plan execution are accessed from
this tab. Use the region selector at the top of the tab to set the analysis
area before opening the ARR or land-types dialog. Independent hotspot and
observed-counterbalancing tools remain available under Experimental.

.. note::
   Refer to the :ref:`tut_ldn_planning` for instructions on using these tools.

.. only:: html

   The :ref:`ldn_planning_process` illustrates the main workflows and each
   tool's inputs, decisions, and outputs.

   .. toctree::
      :maxdepth: 1

      ldnplanning-process

Indicator and data needs
------------------------

The workflow starts with an existing SDG 15.3.1 indicator or status dataset for
the area of interest. The Avoid / Reduce / Reverse (ARR) classification uses
the selected status encoding and can also use productivity dynamics and a
custom risk raster. A separate assignment-reason band records the basis for
the classification.

Classification follows the overall SDG 15.3.1 status first: overall degraded
pixels are **Reverse**, even if an optional risk or productivity input is
provided. The optional inputs identify **Reduce** areas among pixels that are
not degraded overall:

* A 5-class Land Productivity Dynamics (LPD) layer marks class 3, "stable but
  stressed," as an early-warning at-risk condition and assigns those pixels to
  Reduce. LPD classes 1 and 2 are already represented by the overall degraded
  status and do not provide the Reduce signal.
* A custom risk raster assigns pixels above the configured threshold to
  Reduce. The same raster can also estimate avoided losses during planning
  when its selected band contains probabilities from 0 to 1; enable that
  option in the ARR setup. Other risk scores are used only for classification.
  There is no separate loss-risk raster input in run settings.
* If neither optional input is supplied, valid non-degraded pixels default to
  **Avoid**, and local risk should be assessed separately.
* If both optional inputs are supplied, both must contain valid values and
  either at-risk signal is sufficient for Reduce.
* Valid non-degraded pixels with no at-risk signal are **Avoid**. Missing values
  in a supplied optional input leave non-degraded pixels unclassified rather
  than interpreting them as no risk.

Other inputs depend on the analysis:

* Categorical rasters can define land types for like-for-like accounting.
  Class names are read from a ``.csv`` or ``.txt`` key with the same file
  name as each raster (class value in the first column, name in the second).
* Value layers can use a band of any Trends.Earth dataset, such as soil
  organic carbon or land cover, or a raster or polygon dataset imported once
  as a managed planning input with recorded provenance. Values are per
  hectare: an amount (for example t C/ha), a unitless score, or a value for
  each category. For land cover, class names, colors and codes come from the
  selected band's stored legend.
* Interventions specify eligible ARR classes, effectiveness, and relative
  cost. Targets and objectives specify what is measured (area or a value
  layer), the direction (at least, at most, maximize, minimize), an amount for
  targets, and the accounting method. Plan-level **exclusions** remove areas or
  land-cover classes, such as protected areas, from every intervention, target
  and objective.
  All three use **Applies to** to combine selected areas, land types, and classes
  from an optional targeting land-cover layer. Selected areas are unioned;
  land filters intersect them. Areas can be drawn, imported from a polygon
  file, selected from project layers, or chosen as administrative units.
  Imported polygons are copied into the setup; choosing an ID field lets a
  later import of an updated file replace the matching areas. Areas are
  listed alphabetically, and land-cover classes show their legend colours.
  **Show on map** highlights a row's
  eligible pixels and reports their calculated area. Rows without selected
  areas still respect any ARR, land-type, and land-cover filters.
  Search fields help find areas, land types,
  and land-cover classes. Saved areas can be renamed; an area cannot be
  removed while a target, objective, intervention, or exclusion still
  references it.
* The business-as-usual (BAU) rate uses the SDG band used to create ARR.
  The baseline indicator defines the neutrality reference. A separate baseline
  is needed for a status band or a later-period indicator. Jurisdiction
  polygons provide an optional geographic breakdown.

Methods and interpretation
--------------------------

**Hotspot prioritization** ranks zones by the fraction of valid pixels
classified as degraded. It is an independent analysis.

A **value layer** gives every pixel a value per hectare. The optimizer
multiplies values by pixel area, so target and objective totals are in the
layer's unit (for
example t C). Continuous rasters are aligned to the ARR grid by averaging;
categorical rasters use the most common category, and polygon fields are
rasterized. For categories, each class receives a value per hectare in a
table, and classes can be marked as no data. Pixels where a value layer used by
any target or objective has no data are **ineligible** for every intervention,
so a target is never met, and an objective never maximized, on land whose value
is unknown. Value layers that no target or objective uses do not affect the
plan. The run report gives the area removed by
exclusions and by missing values.

Choose **Add value layer...** to select a band of a Trends.Earth dataset or a
previously imported planning input, or to import a new raster or polygon
dataset into managed Trends.Earth storage. The picker lists datasets whose
raster or vector bounding footprints cover at least 99% of the current area.
This does not guarantee valid values throughout the area. Value layers are
stored in the setup; a value layer cannot be deleted while a target or
objective uses it.

ARR classification and saved land-types dropdowns include only datasets whose
footprints cover at least 99% of the current setup area. This excludes
classifications with less than 99% setup-area coverage.

Under **Run settings**, **Planning unit size** defaults to **Automatic**, which
targets about 500,000 grid cells overall. Enter an approximate cell side length
in kilometres to override it. The optimizer rounds to whole input pixels,
with a minimum of one pixel. Larger cells can speed up compactness optimization
at the cost of spatial detail in the model; output raster resolution does not
change. Grid blocks are split at target, objective and jurisdiction
boundaries and wherever ARR class, land type, value class, or risk class
differs. Set **Value classes** in each value-layer editor (default 32 per
layer). These are quantile classes; each layer keeps its own count even when
other layers are added. Fewer classes may be populated when values repeat.
The model uses original value totals, and pixels within a class are chosen
using their own values. Administrative level-1 boundaries can define regions
for targets, objectives or reporting, but are never used as single, coarse
planning units.

The advanced **Maximum planning strata** setting (default 2,000,000) stops the
run if the actual number of strata is too large. Reduce class counts, use a
coarser planning grid, or explicitly
raise the guard if sufficient memory is available. The limit is checked
before stratum summaries and model construction, not before all raster
processing, so it is not a memory guarantee. **Loss-risk classes** (default 32)
controls quantile classes for the optional 0–1 loss-probability raster configured
in ARR classification. It is separate from value-layer classes. **Net improvement
vs BAU** accounting requires this probability raster; a classification risk
score that is not marked as a probability is not used for loss accounting.

In **Targets**, **At least** and **At most** set an amount, in ha,
km², % of eligible area, % of selected area, or a custom unit for area, and in
the layer's unit or % of eligible value for a value layer. In **Objectives**,
**Maximize** and **Minimize** specify a measure without an amount; without a
value layer it maximizes or minimizes treated area. The **Run mode** decides
how targets and objectives are traded:

* **Meet all targets at lowest cost** (default) meets every target at minimum
  cost; objectives then choose among the cheapest plans.
* **Most benefit** meets every target and optimizes the objectives first, then
  minimizes cost. It needs at least one objective. A budget is optional;
  without one, an at-most target (for example "at most 30% of forest") limits
  how much land is treated.
* **Best progress toward targets within a budget** minimizes the weighted
  shortfall of at-least targets within the budget, then optimizes the
  objectives, then minimizes cost.

In budget mode, objectives come before cost because the budget is treated as
money available to spend. Once targets are as close as possible, the remaining
budget is used to increase the objectives, until at-most targets or the budget
are reached; cost is then minimized among equally good plans, so no money is
spent without adding benefit. If cost came before the objectives, most of the
budget would remain unused and a request such as "maximize soil carbon within
this budget" would be ignored. Choose **Meet all targets at lowest cost** for the
cheapest plan. The report shows any unspent budget.

With two or more objectives, **Combine objectives** in **Objectives** offers two choices.
**Weighted sum** scales each objective by its best achievable value, so
objectives in different units are comparable, and uses the objective weights as
relative importance. **In listed order** optimizes objectives in numbered
order. Use the up and down arrows to change their priority. The optimizer
keeps each within the **Objective tolerance** (default 0.1%) of its best
before considering the next. Targets are not ranked.

The default cost is relative cost per km². Each intervention can also have its
own optional **Cost raster** of per-pixel multipliers, set in the intervention
editor, so the cost of treating a pixel is the relative cost times that
intervention's raster value (1 without a raster). Pixels where the raster has
no data cannot receive that intervention; other interventions are unaffected.
Costs are averaged within planning strata rather than splitting them. The
optimizer then distinguishes cheaper from more expensive strata using the
intervention's **Cost classes** (default 32 quantile classes of the stratum
averages). More classes enlarge the model but never add strata. Plans saved
with the former plan-wide cost raster apply it to every intervention that has
no raster of its own.

.. _ldn_planning_compactness:

The **Prefer compact intervention areas** checkbox is selected by default.
Compactness favors fewer, larger patches while preserving targets and hard
constraints. Uncheck it for a quicker run when patch shape is not a priority.

The collapsed **Advanced compactness settings** group lets you adjust the
trade-off:

* **Balance** (default **Automatic**) controls how strongly the optimizer
  favors compactness relative to cost or benefit. Choose **More efficient**
  to give up less cost or benefit, or **More compact** to favor larger patches.
* **Maximum cost or benefit given up** (default 10%, range 0–50%) is an upper
  limit on how much worse that result may be than the best non-compact plan.
  The actual change can be smaller. Targets and budgets remain in force.
* **Allow patches to combine different interventions** is off by default.
  Turn it on when adjacent areas assigned different interventions should count
  together as one patch.
* **Time limit** defaults to **Automatic**, which uses a share of the overall
  solver time budget. Set a number of seconds to cap compactness optimization;
  solver calls use the remaining budget, but synchronous model setup cannot be
  interrupted and can exceed it. Raster preparation and output/report writing
  also add time beyond the optimization budget.
* **Optimization method** defaults to **Automatic**. It uses the MILP only
  for smaller candidate sets and uses the fast greedy method above 25,000
  candidates. **Fast (greedy)** skips the MILP; **Full (MILP)** attempts it
  up to the 100,000-candidate safety limit.
  **Restore defaults** returns these controls to their recommended values.

A plan report summarizes the compactness result, including the trade-off and
changes in boundary and patch statistics.

For large plans, Automatic may skip the exact compactness solve to avoid
constructing a very large model. A faster approximate method then groups the
intervention areas, which may leave them more scattered. Targets, budgets and
limits are still met. When this happens, the plan's result summary shows
**Exact compactness solve skipped**, and the report gives the reason under
**Warning** and **Exact compactness solve**. To get an exact solve, plan a
smaller area or select **Full (MILP)** if the problem is within the safety limit.

**Solver threads** defaults to **Automatic** and applies to HiGHS via highspy.
It is ignored by the SciPy backend. The report includes separate timings for
planning-unit construction, LP model construction and solve, compactness
fallback/model setup/solver stages, and allocation output.


Compactness is not connectivity. It reduces the boundary of the treated area,
but does not test whether selected areas connect functionally, identify
corridors, or guarantee a connected patch. A connectivity-importance surface
can be supplied as a value layer and maximized, but that only favors the
locations highlighted by the surface; the optimizer does not calculate
connectivity between the selected locations. See
:ref:`ldn_planning_process` for details and limitations.

The optimizer uses the open-source HiGHS solver through SciPy by default. If
the optional ``highspy`` package is installed in the Python environment used
by QGIS, the **Solver** setting also offers **HiGHS via highspy (parallel)**,
which can use several processor threads and stop a run more promptly when it
is cancelled. Installing ``highspy`` does not change the solver automatically;
select it for each plan. A plan saved with this solver will not run on a
computer without ``highspy``. To install it, close QGIS and then:

* **Windows:** open **OSGeo4W Shell** from the QGIS folder of the Start menu
  (right-click it and choose **Run as administrator** if QGIS is installed in
  ``Program Files``) and run ``python -m pip install highspy``.
* **macOS:** in Terminal, run the Python bundled with QGIS, for example
  ``/Applications/QGIS.app/Contents/MacOS/bin/python3 -m pip install --user highspy``.
  Adjust the path if QGIS is installed elsewhere or the application has a
  different name, such as ``QGIS-LTR.app``.
* **Linux:** for QGIS installed from distribution or QGIS packages, run
  ``python3 -m pip install --user highspy``. If pip reports an
  "externally-managed-environment" error, add ``--break-system-packages``,
  which installs only into your user directory when used with ``--user``. For
  the Flatpak, run
  ``flatpak run --command=pip3 org.qgis.qgis install --user highspy``.

Restart QGIS. If the installation succeeded, **HiGHS via highspy (parallel)**
appears in the **Solver** list.

Targets and objectives can measure treated area, effectiveness-weighted area,
or net results
against BAU when the required outcome assumptions are available. Each plan
creates an allocation map and evaluates it against the BAU projection in the
same run. Projected effects are estimates based on the input data and
effectiveness assumptions, not observed gains.

The **Intervention** layer identifies the action allocated to each pixel. The
scenario layers **P(reverse)**, **P(reduce)**, and **P(avoid)** show the assumed
effectiveness (0-100%) of allocated actions in each ARR class. Untreated pixels
in that class have value 0. Pixels in another ARR class are labelled **Not
eligible (other ARR class)** (value -1), while areas outside the area of
interest or with missing inputs are no data. Plans run before this labelling
was added show ineligible pixels as no data; re-run the plan to separate them.
For example, a Reverse action with 60% effectiveness appears in both the
Intervention layer and **P(reverse)**, with value 60 in the latter. These
probability layers are stored separately from the allocation layers, but are
loaded together when opening a completed plan's maps.

Choose a setup at the top of the panel before preparing inputs. Its name field
is directly below the selector; use **Save name** or press Enter to save a
name change. Other edits save automatically. The adjacent settings button opens
actions to create, delete, save, or load setups.
Each named setup stores ARR, land types, value layers, exclusions, targets and objectives, interventions,
baseline, reporting settings, years, regions, and optimizer settings. Use
the settings button's **New blank setup** action to start another setup with
the current inputs.

Choose **Delete active setup...** and confirm to permanently remove the selected
setup. The panel switches to the first remaining setup, or opens a fresh blank
setup if none remain. Datasets, exported setup files, and completed runs are
not deleted.

**Save setup to file...** exports JSON and **Load setup from file...** imports
it as an editable setup; these files store references and configuration, not
raster data. Each dataset reference also saves its band's name, year, type and
units. Dataset IDs and band numbers change when a dataset is republished and
differ between installations. When a loaded setup uses an unavailable
dataset, **Reassign missing datasets** opens. Choose a replacement for each
missing dataset; bands are preselected by matching the saved band details.
Value layers keep their links to targets and objectives, and land-cover
filters move to the new targeting band. Choose **Reassign missing
datasets...** from the settings button to reopen the dialog later. Editing an
unavailable value layer also offers a replacement dataset, and choosing
another **Land cover for targeting** band offers to move existing
land-cover filters to it. Completed runs remain immutable. **Copy completed run to new setup...**
creates a new editable setup using a completed plan's settings.

Degraded classes in SDG 15.3.1 indicator and status bands are cumulative over
the period recorded in the band's metadata. The BAU rate is therefore the
degraded area of the ARR input divided by the number of years in that period.
This rate is
extrapolated linearly from the end of the period to the target year. This
unconstrained projection can exceed the assessed area, especially over long
horizons. The national comparison is a simplified aggregate, and avoided-loss
estimates are upper bounds. Examine results within each land type when
considering like-for-like neutrality. The separate **LDN Counterbalancing**
assessment examines observed gains and losses by land type. Scenario
projections describe possible future outcomes; observed assessments use
measured status data.

**References**

* Cowie, A. L., et al. (2018). Land in balance: The scientific conceptual
  framework for Land Degradation Neutrality. *Environmental Science & Policy*,
  79, 25-35.
* UNCCD (2025). *Good Practice Guidance Addendum for SDG Indicator 15.3.1*,
  advanced unedited version.
