.. _tut_ldn_planning:

Land Degradation Neutrality Planning
====================================

* **Objective**: Develop and compare LDN plans using open-source
  optimization.
* **Internet access**: Required to download administrative boundaries or
  remote datasets; local analyses run on your computer.

.. note::
   Refer to :ref:`background_ldn_planning` for the data requirements,
   methodology, and interpretation of the results.

.. only:: html

   Use the :ref:`ldn_planning_process` diagrams to see how the tools connect,
   including how goals, planning units, and priority preferences work together.

Prepare for analysis
--------------------

1. Open the **LDN Planning** tab in Trends.Earth, after **Datasets** and before
   **News**. An editable setup is created automatically. The four sections
   are **Prepare inputs**, optional **Priority layers**, **Interventions and
   goals**, and **Run plan**. All calculations run locally.
   Sections can be collapsed independently; each run creates a separate result
   and preserves earlier outputs. Interventions and goals replace spatial
   targets, and the optimizer replaces manual priority-pixel selection.
2. Set the area of interest with **Change region**. Prepare an SDG 15.3.1
   status dataset for that region using the :ref:`land degradation tutorial
   <tut_land_degradation>`. For a scenario using a reporting-period indicator
   or status input for ARR, also prepare its baseline indicator dataset.
3. Use the **Completed runs** section to inspect output maps and reports. The
   **Datasets** tab remains available for loading outputs and opening report
   folders.

The setup records the current area geometry when it is created. If the
current area changes, return to the setup area or explicitly adopt the new
area in the panel. Review affected selections and update or rerun results as
needed. Setup selections are stored in QGIS settings; the datasets themselves
remain in the usual Trends.Earth data directory. Each plan remembers its
area fingerprint, selected datasets, interventions, goals, name, years, and
optimizer settings. Switching setups restores those selections. The current region
is a global Trends.Earth setting, so switch it back manually if it differs
from the restored scenario area. Working edits persist when switching tabs or
reopening QGIS.

At the top of the panel, choose an **Active setup** before preparing inputs.
The settings button beside it opens actions to create a blank setup or save
and load setup files. Enter its **Setup name** in the field below; changes save
automatically. The selection, name, and actions are grouped together so you
can create or switch setups before configuring the analysis. There is no
separate project-management step.

ARR, land-type, and priority-layer results created from the panel are selected
automatically in their originating setup. **Completed runs** lists completed
plans newest first and is collapsed by default. Use **Open map** and
**Open report** to inspect a run without changing the setup. **Create setup
from this run...** makes a new editable setup. Independent hotspot and
observed-counterbalancing tools remain under Experimental.

.. note::
   If a selection list has no layers, check the current region and complete
   the required preceding analysis. Some lists contain compatible saved
   Trends.Earth datasets for the selected region.

Classify Avoid / Reduce / Reverse
---------------------------------

1. In **Prepare inputs**, select **Classify land...**. Select an SDG 15.3.1
   indicator or status layer. Its recorded band type determines whether it
   uses the **3-class indicator** or **7-class expanded status** encoding.
2. Optionally select a Land Productivity Dynamics (LPD) layer. This 5-class
   layer provides an early-warning signal for land that is not yet classified
   as degraded by the overall SDG 15.3.1 status. For pixels that are not
   degraded overall, LPD class 3 (stable but stressed) is assigned to Reduce;
   the other valid LPD classes do not provide this Reduce signal.
3. Optionally choose a custom risk raster, band, and threshold. Values above
   the threshold indicate a Reduce (at-risk) pixel.
4. Run the task. Inspect the ARR classification with **Map** and open the
   assignment-reason band from **Datasets**. In the absence of risk and
   productivity inputs, every valid pixel that is not degraded overall defaults
   to Avoid. Supplying LPD, a custom risk raster, or both changes this process:
   degraded overall pixels remain Reverse regardless of the optional inputs;
   non-degraded pixels are Reduce when the LPD supplies class 3 or the custom
   risk value exceeds the threshold, and are Avoid when the supplied inputs
   are valid but provide no at-risk signal. If any supplied optional input is
   missing for a non-degraded pixel, the pixel remains unclassified so missing
   data are not interpreted as no risk. Consider the assignment-reason band
   when reviewing the result.

Explore hotspots and define land types
--------------------------------------

These analyses can be run independently of intervention ranking.

* **Degradation Hotspot Prioritization**: Select a status layer and choose
  first-level administrative units, a polygon file, or a regular fishnet
  grid. Run the task and inspect the ranked zones and report. Rank 1 has the
  highest degraded fraction. The encoding is taken from the selected band
  type. Hotspot calculations use the full status raster extent and supplied
  zones, so choose inputs that cover the area you intend to assess.
* **Define land types...**: Add one or more categorical rasters representing
  land potential, such as land cover and soil classes. Each unique
  combination becomes a land type. Run the task to save a reusable layer for
  the scenario breakdown or LDN counterbalancing assessment. The report in
  the dataset folder lists the area of each land type. Priority reports use
  these land type names when saved land types are selected as the setup
  breakdown.

  To name the classes of an input raster, save a class key next to it with
  the same file name and a ``.csv`` or ``.txt`` extension (for example
  ``ecoregions.tif`` and ``ecoregions.csv``). The dialog shows which key was
  found for each raster and how many classes it names. Format the key as
  follows:

  * One class per row. The **first column** is the integer class value used
    in the raster and the **second column** is the class name. Other columns
    are ignored.
  * An optional header row is allowed, and column names can be anything. A
    header row is recognised because its first cell is not a number.
  * Separate columns with commas, tabs, semicolons, ``|`` or spaces. With
    spaces, everything after the class value is the name.
  * Put names that contain the separator in double quotes, for example
    ``27,"São Tomé, Príncipe, and Annobón forests"``. Spreadsheet programs
    add these quotes automatically when saving as CSV. In a key with only two
    columns, unquoted commas in names are also accepted.
  * Each class value can have only one name. Lines starting with ``#`` are
    ignored, and QGIS colour-map exports can be used directly.

  For example:

  .. code-block:: text

     value,name,biome
     1,Albertine Rift montane forests,Tropical moist forests
     27,"São Tomé, Príncipe, and Annobón forests",Tropical moist forests

  Land type names join the class names of each input with " / ", for example
  "Albertine Rift montane forests / Sandy loam". Classes without a name keep
  their numeric value. The names appear in the land-types map legend, the
  reports, and the **Land types** tab of **Applies to**.

Select priority layers
----------------------

1. Select an existing priority-layer result or choose **Create priority layers...**.
   Use **Revise priority layers...** to revise an existing result.
   The setup supplies the ARR
   classification, saved land-type breakdown, and jurisdictions to the
   prioritization dialog. The ARR and land-types dropdowns in the setup panel
   list datasets covering at least 99% of the selected setup area. Set
   breakdowns under
   **Prepare inputs > Baseline and reporting breakdowns**.
   The ranking uses land-type summaries when **Saved
   land types** is selected there; the **Land cover** option applies to
   scenarios.
2. On the **Avoid**, **Reduce**, or **Reverse** tab, choose **Add criterion >
   Use existing dataset...** to use an existing source:

   * **Land cover**: choose a dataset and year. Class names, colors and codes
     are read from the selected band's stored legend. Give the priority a
     name and set any class's score from 0 to 1; all classes default to zero,
     the lowest preference for that criterion. Use **Set all scores...** to
     change non-excluded classes together. A zero-scored class still
     participates in the overall ranking with the other criteria and can be
     selected at threshold zero. Check **Exclude** for classes where the
     response should never occur (for example, water or built-up areas):
     excluded locations receive priority zero, are flagged, and are never
     selected at any threshold or area limit. Missing input values remain
     unscored. Exclusions apply only to the response the priority is used for
     by default. Check **Apply exclusions to all responses** to apply them
     across Avoid, Reduce, and Reverse. A priority may contain only exclusions.
   * **Previously imported prioritization inputs**: choose a dataset, then
     pick one of its saved priorities or create a new one. In the priority
     editor, choose the band or numeric field from a dropdown, then
     either:

     * **Continuous values**: choose whether higher or lower values receive
       higher priority and set the normalization range. **Use observed range**
       fills the range from the data, shows a compact histogram of the value
       distribution, and reports whether the statistics are sampled or exact.
       Values outside the range are clamped.
     * **Categories / classes**: select **Discover categories from data** and
       set scores for codes in the table. Every valid code not given a custom
       score defaults to zero; missing values remain unscored. **Exclude**
       works as described for land cover. Categorical data always use
       nearest-neighbour alignment.

   Priorities are saved with the dataset and can be changed later with
   **Actions > Edit priority...**. Priority edits preserve the dataset's
   legend.
   The picker lists datasets whose raster or vector bounding footprints cover
   at least 99% of the current area. Locations outside the footprint or with
   missing values remain unscored; footprint coverage does not guarantee valid
   values throughout the area.
3. Choose **Add criterion > Import custom dataset...** to import a raster or
   polygon file. Choose the raster or polygon file; the importer shows the
   detected bands or vector layers. Give the dataset a name and optionally
   open **Metadata...** to record attribution and source details. Data are
   copied into managed Trends.Earth storage with original values, bands and
   nodata preserved. The dataset appears in the Datasets panel; you can also
   add it to the map after import. Continue to configure its priority
   in the ARR tab where you started. Later, select it under **Previously
   imported prioritization inputs** to reuse it.
4. Add criteria on each response's tab. ARR determines which locations are
   eligible for each response, and criteria rank locations within that class.
   Each criterion card shows its input, scoring
   rule, relative importance, and calculated share of that class's score. Only
   ratios matter: weights 2 and 1 contribute about 67% and 33%. A single
   positive-weight criterion is 100% of its class score regardless of its
   weight; this single criterion therefore ranks locations by its own scores.
   Each class has its own weight ratios. Use **Set equal importance** to reset
   used criteria in a class equally; unchecked criteria remain available for
   later use. A zero-weight criterion contributes nothing. Only missing data
   in a positive-weight criterion leave a location unscored. Class scores
   express relative preferences within a class and cannot be compared across
   classes.
5. Set the task name below the tabs. The priority
   configuration is saved between sessions; **Settings > Export settings...**
   saves it to a file for sharing,
   **Settings > Import settings...** loads saved settings, and **Settings >
   Advanced: add from file...** accepts a one-off dataset. Help is available
   from **Show help**.
6. Run the task, select the completed result under **Priority layers**,
   and examine its priority map and inline coverage. Coverage bands and
   detailed reports are available from **Datasets** and its report folder.
   The Avoid, Reduce and Reverse layers use the same light-to-dark green scale:
   low (0–0.333333), medium (>0.333333–0.666667), and high
   (>0.666667–1) relative priority. Pixels outside the class and pixels missing
   any required criterion appear transparent. Excluded pixels have a priority
   of zero. Consult the coverage bands to distinguish these cases. Compare
   scores only within the same class and repeat with different weights to
   explore sensitivity.

Build and run an optimized plan
-------------------------------

1. In **Prepare inputs**, choose an ARR classification and a compatible
   baseline indicator. The ARR input supplies the BAU rate. For a later-period
   indicator, choose a separate earlier baseline; for a status input, choose
   its matching three-class baseline indicator. The panel checks period
   metadata and recorded input checksums. Set the years for the BAU rate and
   target year. Choose saved land types, land cover, or no breakdown, and
   optional jurisdictions. Jurisdiction polygons define regional goals and
   reporting boundaries; they are not used as the planning units.
2. Optionally create or select **Priority layers**. Criteria score locations
   within each ARR class. The optimizer uses these scores only to choose among
   allocations with the same optimal cost (or the same minimum shortfall and
   cost under a budget). Priority never increases the budget, changes a goal,
   or makes an otherwise more expensive allocation preferable.
3. In **Interventions and goals**, review the default Avoid, Reduce, and
   Reverse interventions. The tables show compact summaries, with map, pencil
   (edit), and delete icons on each row. Click the **Add intervention...** row
   at the end of the table to open an editor, or click a pencil icon (or
   double-click a row) to edit an existing intervention. In the resizable
   editor, select eligible ARR classes, effectiveness (percent), and relative
   cost per km². **Save** applies and automatically saves the row; **Cancel**
   discards its edits, including newly imported or drawn areas. Costs can
   use any consistent relative or monetary unit; an optional cost raster can
   describe spatial variation.
4. Choose **Land cover for targeting** if goals or interventions should filter
   by land-cover class. Its class labels come from the selected dataset's
   legend. In the row editor, open **Choose areas and filters...** under
   **Applies to** and select any combination of
   areas, land types, and land-cover classes. Selected areas are combined
   together; the land filters narrow that area. Draw a polygon, use
   **Import areas from file...**, select features from a project layer, or
   add administrative units. Imported polygons are copied into the setup.
   When importing, optionally choose a name field and an ID field; with an ID
   field, importing an updated version of the file later replaces the areas
   with matching IDs. Areas are listed alphabetically and land-cover classes
   show their legend colours. For a country-level
   administrative setup area (ADM0), its ADM1 units are loaded automatically
   when this dialog opens. The **Areas**, **Land types**, and **Land cover**
   tabs each contain a searchable, scrollable selection table, so long lists
   do not enlarge the window. Filtering a table does not discard selections.
   Use **Add areas...** to import or draw areas or retry loading administrative
   units if a download fails. Rename saved areas as
   needed; remove an area only after removing it from every goal and
   intervention that uses it. **Show on map** highlights the row's eligible
   pixels and reports their area.
5. Use the **Add goal...** row to add at least one goal. In its editor,
   enter a name, choose the
   interventions that count, set its **Applies to** scope, direction, amount
   and unit, and counting method. Amount units include hectares, km²,
   percentages, and a custom unit. Goals can count treated area or
   effectiveness-weighted area. Use a net-versus-BAU goal only when the
   relevant bounded-risk assumptions are available; otherwise interpret BAU
   outcomes as exploratory projections. The hectares-per-unit conversion is
   displayed only for custom units and must be positive. Delete rows with
   their delete icon; an intervention cannot be deleted while any goal uses
   it, so first edit or delete those goals.
6. In **Run settings**, choose **Meet all goals at lowest cost** or
   **Best progress within a budget**. The second objective requires a positive
   budget and minimizes weighted goal shortfall, then cost. The optimizer
   resolves remaining ties using priority. There is no separate allowance to
   spend extra for a higher priority score. The automatic planning-unit
   target is about 500,000 cells. Grid units are split at goal and jurisdiction
   boundaries and where ARR, land type, priority band, risk, or cost changes.
   This preserves useful local choices without creating a solver variable for
   every raster pixel.
7. Check the setup name in the top **Plan setup** group, then choose
   **Optimize and run plan**. The job allocates the interventions, evaluates
   the allocation against BAU, and saves an allocation map and report.
   **Completed runs** lists immutable results; use **Open map** and
   **Open report** to inspect them. **Copy completed run to new setup...** makes a
   new editable setup from the completed run. Setup edits persist in QGIS settings; JSON exports
   configuration and dataset references, not raster data. Restore or replace
   any unavailable referenced dataset before running.

Effectiveness and cost values are assumptions. The BAU comparison is a
projection, not observed gains or a claim that neutrality has been achieved.

Assess observed counterbalancing
--------------------------------

To assess observed gains and losses, open **Experimental > LDN
Counterbalancing**, select a 7-class expanded status layer and a saved layer
from **Define Land Types**, and run the assessment. Inspect results for each
land type. This assessment uses observed status data; scenario outputs
describe projected effects.
