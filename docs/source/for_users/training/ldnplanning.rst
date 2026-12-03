.. _tut_ldn_planning:

Land Degradation Neutrality Planning
====================================

* **Objective**: Explore priority layers and estimate their
  potential contribution to Land Degradation Neutrality (LDN).
* **Internet access**: Required to download administrative boundaries or
  remote datasets; local analyses run on your computer.

.. note::
   Refer to :ref:`background_ldn_planning` for the data requirements,
   methodology, and interpretation of the results.

.. only:: html

   Use the :ref:`ldn_planning_process` diagrams to see how the tools connect,
   including the polygon-only route to a scenario.

Prepare for analysis
--------------------

1. Open the **LDN Planning** tab in Trends.Earth, after **Datasets** and before
   **News**. An editable setup is created automatically; name it using
   **Setup name** in **Scenario setup and run**. All planning calculations run
   locally. The tab shows the
   current region with the usual **Change region** control. Its five sections
   organize work into **Prepare inputs**, **Select priority layers**,
   **Select priority pixels**, **Spatial targets**, and **Scenario setup and run**.
   The two priority steps are optional. Priority layers rank
   eligible locations; spatial targets define where actions occur. Sections
   can be collapsed independently with disclosure arrows; their expanded state
   and scroll position are remembered per setup. Collapsing does not disable
   any input or append a task name to the heading. Untouched priority steps
   show **Optional**. Each run creates a separate result and preserves
   earlier results; inspect the operation-specific settings before running.
   Scenario targets and effectiveness are edited directly in this tab. The
   indicators distinguish matching recorded inputs, mismatches needing an
   update, and unavailable inputs. Analyses record their area and selected
   Trends.Earth source dataset IDs.
   ARR and land-type dropdowns list datasets covering at least 99% of the
   setup area. Other selected inputs are checked for compatibility and
   coverage as applicable. Scenario runs also check input and
   selection-mask checksums. Inline result details show available areas and
   coverage; use **Map** to inspect spatial outputs.
2. Set the area of interest with **Change region**. Prepare an SDG 15.3.1
   status dataset for that region using the :ref:`land degradation tutorial
   <tut_land_degradation>`. For a scenario using a reporting-period indicator
   or status input for ARR, also prepare its baseline indicator dataset.
3. Give each task a descriptive name. Run the calculation,
   then use the panel to inspect selected outputs and open their maps. Use the
   **Completed runs > Open report** action to open a scenario workbook. The **Datasets** tab
   remains available for loading outputs and opening report folders. Keep inputs
   and the region consistent across related planning steps.

The setup records the current area geometry when it is created. If the
current area changes, return to the setup area or explicitly adopt the new
area in the panel. Review affected selections and update or rerun results as
needed. Setup selections are stored in QGIS settings; the datasets themselves
remain in the usual Trends.Earth data directory. Each scenario remembers its
area fingerprint, selected datasets, targets, name, years and
breakdowns. Switching scenarios restores those selections. The current region
is a global Trends.Earth setting, so switch it back manually if it differs
from the restored scenario area. Working edits persist when switching tabs or
reopening QGIS.

Near the end of **Scenario setup and run**, use **Setup actions > New setup**
to start a setup with the current inputs but no spatial targets. **Active setup**
switches the selections across all steps. Each setup keeps its edits as you
switch between them or reopen QGIS. **Setup name**, immediately above
**Setup actions**, renames the active setup and supplies the name for its runs.
There is no separate project-management step.

ARR, land-type and priority-selection results submitted from the panel
are selected automatically in their originating setup when they finish.
Select a priority-layer result explicitly. **Completed runs**, after Run,
lists completed scenarios newest first and is collapsed by default. A run
completed for the active setup is selected automatically. Choosing a run here
does not restore its inputs or change the current setup. Use **Open map** or
**Open report** to inspect it. Use **Create setup from this run...** to create a
new editable setup with the run's saved inputs and targets.
Choose a completed run and **Use as comparison reference**. This only selects
the reference; return to **Scenario setup and run** and choose **Run scenario**
to calculate the comparison, or **Clear comparison reference** to remove it.
Compatibility is checked before submission
and again during execution. Independent hotspot and observed-counterbalancing
tools remain under Experimental.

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

Select priority pixels
----------------------

1. Open the **Create priority selection...** tool. It uses the priority layers
   selected in the setup panel without repeating their selector or summary.
   **Revise priority selection...** edits only the selection settings. Change
   the source priority layers in step 2, not in this dialog.
2. Configure a selection method for each response class. Each class is included;
   there is no separate per-class enable checkbox. Choose either **Choose all
   scored locations meeting a minimum priority score** or **Choose
   highest-priority locations up to an area limit**; only the control for the
   chosen method is shown. Thresholds apply directly to priority scores. Area
   caps apply independently to each class. **Estimate selected area** shows a
   sampled estimate of how much scored area each setting would keep (and, for
   area caps, roughly where the cap binds on the score scale); the final run
   uses the exact deterministic algorithm. Threshold selection includes scored
   pixels at or above the specified value. Area selection ranks pixels by
   score, resolves ties deterministically, and adds whole pixels that fit
   within the area limit. Excluded locations are skipped at every threshold,
   including zero.
3. Run the task. Inspect the selection map and inline actual selected areas.
   Without spatial targets, the priority selection does not define an
   intervention. When spatial targets are loaded, the scenario reapplies these
   settings within the target polygons rather than using this unrestricted
   preview mask.
   To revise the selection settings, change the criteria or selection settings
   and run the relevant steps again.

Build a scenario and compare it with BAU
----------------------------------------

1. In **LDN Planning**, select the setup's ARR. Its SDG input supplies the
   BAU rate. For an indicator input, the same indicator is the default baseline;
   choose a separate earlier baseline when the input describes a later period.
   For a status input, choose its matching three-class baseline indicator.
   The panel checks baseline periods automatically and blocks a run when the
   periods conflict or the relationship cannot be verified from metadata.
   ARR results record input checksums; if the SDG input changes or its recorded
   provenance is missing, recreate the classification.
   Choose saved land types, land cover, or no breakdown, and optional
   jurisdictions in **Prepare inputs > Baseline and reporting breakdowns**.
   New setups start with the
   land-type breakdown unset; creating land types selects the saved breakdown.
   Select first-level administrative units for the selected country or choose
   a polygon file directly from the **Jurisdictions** dropdown. To replace a
   polygon file, select its entry in the dropdown again.
2. In **Spatial targets**, polygons define the interventions. A
   selected priority selection is used automatically only when spatial targets
   are loaded; there are no separate on/off toggles:

   * **Spatial targets only:** Create a layer to draw polygons in QGIS, or
     import a polygon file. Set each target's ``intervention`` to ``avoid``,
     ``reduce``, or ``reverse`` and its
     ``effectiveness`` to a fraction from 0 to 1. For imports, map fields or
     provide defaults and explicitly select fraction or percent units. Use
     the **Saved spatial-target layer** picker to load the selected layer
     immediately. Importing a polygon file also loads it. For drawn targets,
     save the edits and choose the layer to load its polygons.
   * **Priority selection and spatial targets:** Select a priority-selection
     result and load spatial targets. The tool reapplies saved priority
     selection settings only to pixels inside the union of the target
     polygons. Thresholds and area limits are evaluated after filtering to
     those polygons; area limits apply per ARR class over the polygon union.
     Each polygon remains authoritative for intervention and effectiveness;
     only selected pixels of the matching ARR class are treated. Selected
     pixels outside the polygons are never treated. If applicable
     target polygons overlap, the highest effectiveness applies, not their sum.
   * **Priority selection only:** No spatial target defines an intervention,
     so the scenario has no intervention targets.
   * **Neither:** The scenario has no intervention targets.

   The last two combinations display **No spatial targets**. Choosing a layer
   again refreshes its snapshot. Replacing loaded targets requires confirmation;
   cancelling leaves the previous targets and selection unchanged.
   Loading snapshots live QGIS edits and leaves the source layer unchanged.
   **Remove spatial targets** clears the snapshot, not the source layer.
   Priority selections rank pixels but do not define intervention type or
   effectiveness.
3. In **Scenario setup and run > Projection period**, review the start and end
   years. When usable period metadata is available, these years are read from
   the ARR input and locked. For an indicator, they are that band's own period.
   For a status band, they run from the baseline start to the reporting end.
   If the necessary metadata is unavailable, enter the years for the period
   measured by the selected rate band. The BAU rate is that band's degraded
   area divided by the number of years in the period, projected linearly from
   the end year. Set the projection target year.
4. In **Scenario setup and run**, enter **Setup name** next to **Setup actions**.
   This names the complete setup and its scenario runs.
   **Setup actions > Save setup to file...** exports
   the complete scenario configuration, including all planning-panel
   selections and projection context. Choose **Load setup from file...** to
   restore those settings as a new setup without running a calculation.
   Incomplete setups can also be saved. Edits persist automatically in QGIS
   settings; JSON files contain references, not raster data. Any referenced
   dataset needed for the run must be restored or replaced if unavailable.
   If the current
   global region differs from the saved scenario area, switch back to that
   region before running.
5. Review readiness, which reflects the current setup rather than a historical
   run. A stale priority selection must be revised or cleared when used with
   spatial targets; it does not block a scenario without spatial targets.
   Select **Run scenario**, then open **Completed runs** to inspect its map
   and workbook using **Open map** and **Open report**. Reverse
   contributes expected gains, while Avoid and Reduce contribute expected
   avoided losses. Compare assumptions and results by land type, along with
   the simplified national BAU comparison. A new run creates a saved result;
   the new result is selected when it belongs to the active setup.
   A scenario with no spatial targets
   produces a zero-intervention result, whether or not a priority selection
   has been selected.

For a comparison between saved scenarios, use the same area, ARR and status
inputs, encodings, time horizon, land types, and jurisdictions. Comparisons
also require recorded checksums and matching input paths, except that
single-file GeoJSON jurisdictions, including downloaded administrative
boundaries, can have different paths when their checksums match. Changed
boundaries or missing checksums prevent comparison. Explore uncertainty by
changing effectiveness, criteria, weights, or targets and running additional
scenarios.

Assess observed counterbalancing
--------------------------------

To assess observed gains and losses, open **Experimental > LDN
Counterbalancing**, select a 7-class expanded status layer and a saved layer
from **Define Land Types**, and run the assessment. Inspect results for each
land type. This assessment uses observed status data; scenario outputs
describe projected effects.
