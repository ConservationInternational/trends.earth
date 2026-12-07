.. _background_ldn_planning:

Land Degradation Neutrality Planning
====================================

Background
----------

Land Degradation Neutrality (LDN) aims to maintain or enhance the amount and
quality of land-based natural capital. Planning for LDN considers the response
hierarchy of **Avoid**, **Reduce**, and **Reverse**: protect land from
degradation, reduce ongoing degradation, and restore degraded land.

The experimental LDN Planning tools in Trends.Earth combine SDG 15.3.1 data,
planner-defined interventions and goals, and an open-source optimizer to
identify candidate allocations. The **LDN Planning** tab, after **Datasets**
and before **News**, groups work into **Prepare inputs**, optional **Priority
layers**, **Interventions and goals**, and **Run plan**. Goals replace
spatial targets, and the optimizer replaces manual priority-pixel selection.
Priority layers only prefer higher-scoring land among allocations that are
equally optimal for the selected objective; they do not set costs, amounts, or
intervention locations by themselves. A completed plan includes an allocation
map, optimization diagnostics, and a BAU comparison. **Completed runs** opens
maps and reports without changing the active setup.

ARR classification, land-type definition, priority scoring, and plan execution
are accessed from this tab. Independent hotspot and observed-counterbalancing
tools remain available under Experimental.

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
  Class names are read from a ``.csv`` or ``.txt`` key with the same file
  name as each raster (class value in the first column, name in the second).
* Prioritization criteria can use an existing land-cover dataset directly or
  previously imported prioritization inputs. Land-cover class names, colors
  and codes come from the selected band's stored legend. Other raster and
  polygon inputs can be imported once as managed datasets with recorded
  provenance, then reused through saved priorities. An advanced option
  also accepts a file directly.
* Interventions specify eligible ARR classes, effectiveness, and relative
  cost. Goals specify target amounts, direction, and how outcomes are counted.
  Both use **Applies to** to combine selected areas, land types, and classes
  from an optional targeting land-cover layer. Selected areas are unioned;
  land filters intersect them. Areas can be drawn, imported from a polygon
  file, selected from project layers, or chosen as administrative units.
  Imported polygons are copied into the setup; choosing an ID field lets a
  later import of an updated file replace the matching areas. Areas are
  listed alphabetically, and land-cover classes show their legend colours.
  **Show on map** highlights a row's
  eligible pixels and reports their area. Priority layers only break ties
  among optimal-cost allocations. Search fields help find areas, land types,
  and land-cover classes. Saved areas can be renamed; an area cannot be
  removed while a goal or intervention still references it.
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

Planning units are derived automatically from the raster grid, targeting about
500,000 cells overall. Grid blocks are split at goal-region and jurisdiction
boundaries and wherever ARR class, land type, priority band, risk, or cost
differs. Administrative level-1 boundaries can define goals or reporting
regions, but are never used as single, coarse planning units.

The default objective, **Meet all goals at lowest cost**, meets the specified
goals at minimum cost. **Best progress within a budget** minimizes weighted
goal shortfall, then cost. Priority only breaks ties after the best cost or
shortfall is fixed; there is no user-selected cost allowance for improving
priority. The default cost is relative cost per km², with an optional cost
raster for spatial differences. Priority scores are converted to within-ARR
class terciles, so raw scores from different classes are never compared.

Goals can measure treated area, effectiveness-weighted area, or net results
against BAU when the required outcome assumptions are available. Each plan
creates an allocation map and evaluates it against the BAU projection in the
same run. Projected effects are estimates based on the input data and
effectiveness assumptions, not observed gains.

Choose a setup at the top of the panel before preparing inputs. Its name field
is directly below the selector; the adjacent settings button opens actions to
create a blank setup or save/load setup files. Edits save automatically.
Each named setup stores ARR, land types, priority layers, goals, interventions,
baseline, reporting settings, years, regions, and optimizer settings. Use
the settings button's **New blank setup** action to start another setup with
the current inputs.
**Save setup to file...** exports JSON and **Load setup from file...** imports
it as an editable setup; these files store references and configuration, not
raster data. Completed runs remain immutable. **Copy completed run to new setup...**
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
