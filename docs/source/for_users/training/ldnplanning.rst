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
   For downloadable setups and six guided exercises using public national
   datasets, see :ref:`tut_ldn_country_examples`.

.. only:: html

   Use the :ref:`ldn_planning_process` diagrams to see how the tools connect,
   including how targets and objectives, value layers, and planning units work
   together.

Prepare for analysis
--------------------

1. Open the **LDN Planning** tab in Trends.Earth, after **Datasets** and before
   **News**. An editable setup is created automatically. The three sections
   are **Prepare inputs**, **Plan design**, and **Run plan**. All
   calculations run locally.
   Sections can be collapsed independently; each run creates a separate result
   and preserves earlier outputs. Define interventions, targets and objectives
   to describe the plan; the optimizer allocates eligible pixels to interventions.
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
area fingerprint, selected datasets, value layers, exclusions, interventions,
targets and objectives, name, years, and optimizer settings. Switching setups restores those selections. The current region
is a global Trends.Earth setting, so switch it back manually if it differs
from the restored scenario area. Working edits persist when switching tabs or
reopening QGIS.

At the top of the panel, choose an **Active setup** before preparing inputs.
The settings button beside it opens actions to create a blank setup, save and
load setup files, or **Delete active setup...**. Deletion leaves datasets and
completed runs intact. To rename the active setup, edit **Setup name** and
choose **Save name** or press Enter.

ARR and land-type results created from the panel are selected
automatically in their originating setup. **Completed runs** lists completed
plans newest first and is collapsed by default. Use **Open map** and
**Open report** to inspect a run without changing the setup. **Copy completed
run to new setup...** makes a new editable setup. Independent hotspot and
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

These analyses can be run independently of the optimized plan.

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
  the dataset folder lists the area of each land type. Plan reports use
  these land type names when land types are selected in the setup.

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

Build and run an optimized plan
-------------------------------

1. In **Prepare inputs**, choose an ARR classification and a compatible
   baseline indicator. The ARR input supplies the BAU rate. For a later-period
   indicator, choose a separate earlier baseline; for a status input, choose
   its matching three-class baseline indicator. The panel checks period
   metadata and recorded input checksums. Set the years for the BAU rate and
   target year. Results are broken down by the selected land types. Without
   land types, you can choose a land-cover dataset for the breakdown, or
   leave it unset for no breakdown. Choose optional jurisdictions.
   Jurisdiction polygons define regional targets and objectives and
   reporting boundaries. The optimizer generates the planning units.
2. In **Plan design**, review the default Avoid, Reduce, and
   Reverse interventions. The tables show compact summaries, with map, pencil
   (edit), and delete icons on each row. Click the **Add intervention...** row
   at the end of the table to open an editor, or click a pencil icon (or
   double-click a row) to edit an existing intervention. In the resizable
   editor, select eligible ARR classes, base effectiveness (percent), and
   relative cost per km². Optionally use **Effectiveness raster** and **Cost
   raster** to provide spatially varying multipliers from any band of a
   GDAL-readable raster file. Browse to the file, then choose the band from
   the **Band number** dropdown. Effectiveness raster values must be between
   0 and 1 and multiply the base effectiveness; cost raster values must be
   non-negative and multiply the relative cost. For example, an effectiveness
   of 80% with a raster value of 0.5 gives 40% effectiveness at that pixel.
   No-data in either selected band makes that pixel unavailable for the intervention.
   **Effectiveness classes** and **Cost classes** control how finely the
   optimizer distinguishes the raster values; higher counts enlarge the model.
   Optionally enter expected SOC or productivity-index change per treated
   hectare by the target year, and choose an assumed destination land-cover
   class for allocated pixels. These response rates and transitions are
   scenario assumptions. **Save** applies and automatically saves the row;
   **Cancel** discards its edits, including newly imported or drawn areas.
   Costs can use any consistent relative or monetary unit.
3. Choose **Land cover for targeting** if interventions, targets or objectives
   should filter
   by land-cover class. Its class labels come from the selected dataset's
   legend. In the row editor, open **Choose areas and filters...** under
   **Applies to** and select any combination of
   areas, land types, and land-cover classes. Selected areas are combined
   together; the land filters narrow that area. Draw a polygon, use
   **Import areas from file...**, select features from a project layer, or
   add administrative units. After drawing a polygon, enter a name for the
   area, or cancel the name prompt to discard that polygon. Imported polygons
   are copied into the setup. When importing, optionally choose a **Name field**
   and an **ID field**; choosing an ID field lets you replace areas with
   matching IDs by reimporting an updated file. Areas are listed alphabetically
   and land-cover classes show their legend colours. For a country-level
   administrative setup area (ADM0), its ADM1 units are loaded automatically
   when this dialog opens. The **Areas**, **Land types**, and **Land cover**
   tabs each contain a searchable, scrollable selection table, so long lists
   do not enlarge the window. Filtering a table does not discard selections.
   Use **Add areas...** to import or draw areas or retry loading administrative
   units if a download fails. **Show on map** highlights the row's eligible
   pixels and reports their area.
4. Optionally add **Value layers** for targets and objectives that measure
   something other than
   area, such as soil organic carbon or a biodiversity score. Click **Add value
   layer...** and choose a band of a Trends.Earth dataset (land cover is listed
   separately) or a previously imported planning input, or choose **Import new
   dataset...** to copy a raster or polygon file into managed Trends.Earth
   storage with its values, bands and nodata preserved. The list shows datasets
   whose bounding footprints cover at least 99% of the current area. In the
   value-layer dialog, give the layer a name, choose the raster band or numeric
   field, and choose what the **Values are**:

   * **Amount per hectare** (for example t C/ha), with the **Unit of totals**
     (t C). **Show value range...** reports the observed range and a compact
     histogram.
   * **Score per hectare**, a unitless index.
   * **Categories with a value per hectare**: choose **Discover categories from
     data** (for land cover, classes come from the band's stored legend), then
     enter a value per hectare for each category, or use **Set all values...**.
     Check **No data** for categories that should count as missing.

   Values are multiplied by pixel area. Pixels where a value layer used by any
   target or objective has no data are not eligible for any intervention, so check the layer
   covers the land you want to plan. Set **Value classes** for this layer
   (default 32, range 2–1024). More classes give the optimizer finer choices,
   at the cost of a larger model. Each layer retains its requested count when
   additional layers are added. Layers with fewer distinct values can use
   fewer classes. Each value layer row shows its
   class count and has **Add to map**, edit and delete actions; a value layer
   cannot be deleted while a target or objective uses it.
5. Optionally choose **Edit exclusions...** under **Exclusions** to remove areas
   or land-cover classes, such as protected areas or urban land, from the whole
   plan. Exclusions apply to every intervention, target and objective. Targets in "% of
   eligible area" leave excluded land out.
6. Use **Add target...** under **Targets** or **Add objective...** under
   **Objectives** to add at least one target or objective. In either editor,
   enter a name, choose the interventions that count, and set its **Applies
   to** scope. Choose the **Measure**: **Area**, a value layer, or an outcome
   response configured on the selected interventions. Outcome responses
   require every selected intervention to have the same unit and reporting
   period, and use the treated-area accounting method. Then choose a direction:

   * **At least** or **At most** makes a *target*: enter an amount and unit.
     Area units include hectares, km², % of eligible area, % of selected area,
     and a custom unit; value units are the layer's unit or % of eligible value;
     outcome units are the response unit or % of eligible response capacity.
   * **Maximize** or **Minimize** makes an *objective*, which has no amount.
     Set its **Weight** if several objectives are combined as a weighted sum.

   The **Accounting method** sets how much each allocated hectare counts
   (hover over each option for a short explanation):

   * **Treated area** counts every allocated hectare in full. Use it for
     commitments stated as area under management, such as "restore 10,000 ha".
   * **Effective area** multiplies each hectare by the intervention's
     effectiveness (and any effectiveness raster), so 100 ha at 60%
     effectiveness counts as 60 ha. Use it when only successful treatment
     should count toward a target.
   * **Net improvement vs BAU** counts only the gain over business as usual.
     Reverse on degraded land counts as effective area, because that land
     stays degraded without action. Avoid and Reduce count effective area
     multiplied by the per-pixel BAU loss-risk probability, because land that
     would not have degraded anyway gains nothing from protection. A pixel
     with a 20% loss risk treated at 100% effectiveness counts as 0.2 ha per
     hectare. Provide a bounded (0–1) loss-risk raster when Avoid or Reduce
     targets and objectives use this method.

   The three methods give the same result when effectiveness is 100% and, for
   net improvement, only Reverse is counted. Net-improvement results are
   area-equivalent scenario estimates; interpret them with the selected
   baseline, denominator, risk assumptions, and land type scope. Outcome
   responses are already given per treated hectare, so they always use
   **Treated area**. The hectares-per-unit conversion is displayed only for
   custom units and must
   be positive. Delete rows with their delete icon; an intervention cannot be
   deleted while any target or objective uses it, so first edit or delete
   those rows.
7. In **Run settings**, choose the **Run mode**:

   * **Meet all targets at lowest cost**: every target is met at minimum cost;
     objectives then choose among the cheapest plans.
   * **Most benefit**: every target is met and the objectives are optimized
     first, then cost. It needs at least one objective. The **Budget** is
     optional; without one, an at-most target should limit how much land is
     treated. A hint below the objective warns if neither limits the plan.
   * **Best progress toward targets within a budget**: requires a positive
     **Budget**. The optimizer minimizes weighted relative shortfall for
     at-least targets, then optimizes the objectives, then minimizes cost.
     At-most targets remain hard limits.

   The report shows any unspent budget after whole-pixel allocation.

   With two or more objectives, **Combine objectives** appears in the
   **Objectives** section. **Weighted sum** scales each objective by its best
   achievable value and applies the weights shown in the table. **In listed
   order** numbers the objectives by priority; use the up and down arrows to
   change that order. The optimizer keeps each objective within the
   **Objective tolerance** (default 0.1%) of its best before optimizing the
   next one. Targets are not ranked.
   The report lists each objective's achieved value, its best value, and
   **Share of best**. In listed-order runs, a later objective's best is
   conditional on the earlier objectives remaining within tolerance.
   Set value-layer resolution in each layer's **Value classes** control;
   pixels within a class are still chosen using their own values. The
   advanced **Loss-risk classes** setting (default 32) applies to the loss
   probability raster. Each intervention's optional cost and effectiveness
   rasters have independent **Cost classes** and **Effectiveness classes**.
   In **Run settings**, **Planning unit size** defaults to
   **Automatic** (about 500,000 grid cells). For large runs, try a larger cell
   side length in kilometres to make the planning grid coarser without changing
   output raster resolution. Grid cells are split by scope and can be
   refined within some small area targets. Strata keep different ARR and
   land types, classes and data availability separate.

   **Maximum planning strata** (default 2,000,000) is a separate resource
   guard. If the actual number of strata exceeds it, the run stops before
   building summaries and the model. The run preserves requested class counts.
   Reduce layer class counts or use a coarser planning grid. Raise the guard
   only if enough memory is available.
   Identifying strata also needs memory; a run can exhaust available memory
   before reaching the guard.

   Leave **Prefer compact intervention areas** selected to favor larger
   patches. For a quicker trial run, uncheck it. The collapsed
   **Advanced compactness settings** can select Fast, Balanced, Thorough or
   Full spatial search. Balanced and Thorough search one- and two-neighbor
   rings around the starting allocation when the complete candidate set exceeds
   the safety limit. See :ref:`the compactness settings
   <ldn_planning_compactness>` for details. The intervention-pair affinity
   settings control how different actions' shared edges are scored. Assess
   functional connections between patches separately.

   **Optimization time budget (seconds)** defaults to 600. Solver stages
   use the remaining budget, and **Automatic** compactness time uses up to
   180 seconds of that remaining time. Synchronous model setup can overrun
   the budget. The total job includes raster preparation, allocation writing,
   BAU evaluation and reporting.
8. Check the setup name in the top **Plan setup** group, then choose
   **Optimize and run plan**. The job allocates the interventions, evaluates
   the allocation against BAU, and saves an allocation map and report.
   Transition-configured runs include
   an assumed scenario land-cover band. Outcome targets and objectives,
   and the report, identify units, periods, denominators, achieved amounts,
   and areas shared between them.
   **Completed runs** lists immutable results; use **Open map** and
   **Open report** to inspect them. **Copy completed run to new setup...** makes a
   new editable setup from the completed run. Setup edits persist in QGIS
   settings. JSON exports contain configuration and dataset references;
   keep the referenced rasters available in Trends.Earth. Restore or replace
   any unavailable dataset before running. The report lists each
   target's achieved amount and whether it was met, and each objective's value
   and share of its best achievable value.

Example: most soil carbon on 30% of forest
------------------------------------------

To treat up to 30% of eligible forest while protecting as much soil organic
carbon as possible:

1. Choose a land-cover dataset as **Land cover for targeting**.
2. Add a value layer **Soil organic carbon** from a soil organic carbon dataset,
   with values as **Amount per hectare** and unit **t C**.
3. Edit an intervention (for example Avoid or Reduce) so it applies to the
   forest land-cover class.
4. Add a target **Treat at most 30%**: **Area**, **At most**, 30 **% of eligible
   area**, applying to forest.
5. Add an objective **Maximize SOC**: **Value: Soil organic carbon**, **Maximize**,
   applying to forest.
6. Optionally exclude protected areas under **Exclusions**.
7. Choose **Most benefit** and run the plan.

Check the treated share and the achieved carbon total in the report. Class
resolution, whole-pixel placement, and compactness settings can affect the
allocation. The report shows the achieved value as a share of the LP reference
where defined.

Effectiveness and cost values are assumptions. The BAU comparison projects
future conditions and estimated treatment effects. Assessing observed gains
and progress toward neutrality requires monitoring and like-for-like accounting.

Assess observed counterbalancing
--------------------------------

To assess observed gains and losses, open **Experimental > LDN
Counterbalancing**, select a 7-class expanded status layer and a saved layer
from **Define Land Types**, and run the assessment. Inspect results for each
land type. This assessment uses observed status data; scenario outputs
describe projected effects.
