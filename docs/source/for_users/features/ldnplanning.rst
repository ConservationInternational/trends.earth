.. _background_ldn_planning:

Land Degradation Neutrality Planning
====================================

Background
----------

Land Degradation Neutrality (LDN) aims to maintain or enhance the amount and
quality of land-based natural capital. Planning for LDN considers the response
hierarchy of **Avoid**, **Reduce**, and **Reverse**: protect land from
degradation, reduce ongoing degradation, and restore degraded land.

The experimental LDN Planning tools in Trends.Earth support spatial analysis
and comparison of proposed interventions. They use SDG 15.3.1 data and
user-supplied information to help identify eligible areas, examine priorities,
and estimate potential contributions to an LDN plan. The **LDN Planning** tab,
after **Datasets** and before **News**, keeps setup inputs, intervention
design, editable scenario setups and saved results together in Trends.Earth.
Each scenario retains its own panel selections, projection context and
spatial-target snapshots between sessions, while completed results remain
immutable snapshots. Planning datasets
are grouped into **Prepare inputs**, **Select priority layers**,
**Select priority pixels**, **Spatial targets**, and **Scenario setup and run**.
The two priority steps are optional. Disclosure arrows expand or collapse
sections without changing which inputs are used. Priority layers express relative preferences
within each ARR class; a priority selection applies thresholds or area limits
to those scores. Spatial targets are polygons that define where action may
occur and carry intervention and effectiveness attributes. Compact
area and coverage details
appear beside selected results; use the map to inspect spatial outputs. The
**Completed runs** section opens maps and workbooks without changing the setup.

ARR classification, land-type definition, prioritization, priority selection
and scenario execution are accessed from this tab. Independent
hotspot and observed-counterbalancing tools remain available under Experimental.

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
  Reduce.
* If neither optional input is supplied, valid non-degraded pixels default to
  **Avoid**, and local risk should be assessed separately.
* If both optional inputs are supplied, both must contain valid values and
  either at-risk signal is sufficient for Reduce.
* Valid non-degraded pixels with no at-risk signal are **Avoid**. Missing values
  in a supplied optional input leave non-degraded pixels unclassified rather
  than interpreting them as no risk.

Other inputs depend on the analysis:

* Categorical rasters can define land types for like-for-like accounting.
* Prioritization criteria can use an existing land-cover dataset directly or
  previously imported prioritization inputs. Land-cover class names, colors
  and codes come from the selected band's stored legend. Other raster and
  polygon inputs can be imported once as managed datasets with recorded
  provenance, then reused through saved priorities. An advanced option
  also accepts a file directly.
* Spatial targets supply interventions and effectiveness. An optional priority
  selection is restricted to the spatial-target polygon union; priority
  layers alone never define an intervention.
* The business-as-usual (BAU) rate uses the SDG band used to create ARR.
  The baseline indicator defines the neutrality reference. A separate baseline
  is needed for a status band or a later-period indicator. Jurisdiction
  polygons provide an optional geographic breakdown.

Methods and interpretation
--------------------------

**Hotspot prioritization** ranks zones by the fraction of valid pixels
classified as degraded. **Intervention prioritization** uses a weighted
combination of user-defined
criteria separately within each ARR class. ARR determines which response is
eligible at each location, and the criteria rank locations within that
response. Criterion weights are relative importance values normalized within
their class, so only within-class weight ratios matter. A single positive-weight
criterion contributes 100% of that class's score. Class scores express relative
preferences within a class and cannot be compared across classes. Continuous
values are normalized to a user-defined range; categorical values use
user-defined scores. Missing required criterion data leave a pixel unscored.
For a categorical criterion, every valid category receives a score. A category
without a custom score defaults to zero, the lowest preference for that
criterion; it still participates in the overall ranking with the other
criteria. Missing input values remain unscored. Excluding a category is
different: excluded locations receive priority zero, are flagged in the
coverage layers, and are never selected for intervention. Coverage
distinguishes missing required data, scored locations, and exclusions. The
prioritization dialog takes the ARR classification and reporting breakdowns from the setup
and shows one tab for each of Avoid, Reduce, and Reverse; criteria remain
independently configurable and the ranking is still created as one result.

Choose **Use existing dataset** to select a land-cover band or a previously
imported prioritization input. The selected band's saved legend supplies the
land-cover class names, colors, and codes. The picker lists datasets whose
raster or vector bounding footprints cover at least 99% of the current area.
This does not guarantee valid values throughout the area. Choose **Import custom
dataset** to copy a raster or
polygon input into managed Trends.Earth storage. The imported dataset can be
added to the map, and its priority can be reused in later prioritizations.

ARR classification and saved land-types dropdowns include only datasets whose
footprints cover at least 99% of the current setup area. This excludes
classifications with less than 99% setup-area coverage.

**Select priority pixels** uses either a minimum priority score or a maximum
physical area for each selected class. Thresholds apply directly to relative
priority scores. Area limits apply independently to each class and to whole
pixels, so some of the requested area may remain unused. Excluded categories
are never selected, including when the score threshold is zero. The resulting
selection ranks pixels when spatial targets are present.

**Scenario projection** uses the inputs that are selected or loaded; it has no
separate on/off toggles. Spatial targets are the only source of intervention
locations, intervention types, and effectiveness:

* **Spatial targets only:** apply each polygon's intervention and effectiveness
  to matching ARR-class pixels within its geometry.
* **Priority selection and spatial targets:** rank and select pixels only
  within the union of the target polygons. Thresholds and area limits apply to
  pixels in that union, separately for each ARR class. Polygon attributes
  remain authoritative for intervention and effectiveness; only selected
  pixels of the matching ARR class are treated, and pixels outside the
  polygons are never treated.
* **Priority selection only:** no spatial target defines an intervention, so
  the scenario has no intervention targets.
* **Neither:** the scenario has no intervention targets.

For the last two combinations, the panel displays **No spatial targets**.
Skipping optional priority steps is not a warning. A selected but stale priority
selection must be revised or cleared when spatial targets will use it; it does
not block a run without spatial targets. Run readiness describes the current
setup, not the inputs recorded in a completed run.

Priority selections never create interventions or provide effectiveness.
Overlapping applicable polygons use the highest effectiveness. Reverse
contributes expected gains; Avoid and Reduce contribute expected avoided
losses. These expected areas depend on the input data and effectiveness
assumptions.

Each named scenario saves its own complete set of planning-panel selections and
context, including ARR, land types, priority layers, priority selection,
baseline, reporting settings, years, and jurisdiction settings. Baseline and
shared reporting breakdowns are selected once under **Prepare inputs**;
projection years and **Setup name** are in **Scenario setup and run**.
Near the end of that section, use **Active setup** to switch setups, or
**Setup actions > New setup** to start a new setup with the current input
selections but no spatial targets. Enter **Setup name** beside the save controls;
this name also labels scenario runs. There is no separate project to create.
Edits persist automatically in QGIS settings.
**Save setup to file...** exports a JSON file, and **Load setup from file...**
restores it as a new editable setup. Incomplete setups can be saved;
loading never starts a calculation. The file stores references, not raster data.
Dataset references that are
unavailable on this computer remain visible as unavailable selections and must
be restored or replaced before running. The saved area fingerprint is restored,
but the current Trends.Earth region is global: if it differs, switch back to
the scenario's region before running.

Choosing a saved spatial-target layer loads its polygon snapshot immediately;
importing a polygon file also loads it. Choosing a layer again refreshes its
snapshot. Replacing loaded targets requires confirmation, and cancelling leaves
the previous snapshot and selection unchanged. **Remove spatial targets**
clears the loaded targets, not the source dataset.

**Completed runs**, after **Run scenario**, lists results newest first and is
collapsed by default. **Open map** and **Open report** inspect a run without
changing any setup inputs. **Create setup from this run...** explicitly creates
a new editable setup. **Use as comparison reference** selects a reference for
the next **Run scenario**; it does not calculate anything. The reference is
shown in the setup section and can be cleared there. Completed results are
never overwritten by editing, loading, or running a setup.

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
