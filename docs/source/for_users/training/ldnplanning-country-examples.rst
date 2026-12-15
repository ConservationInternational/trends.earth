.. _tut_ldn_country_examples:

LDN planning examples: Colombia and Kenya
=========================================

These six exercises use downloadable setups and the public Trends.Earth
national SDG 15.3.1 packages. Load each setup using **LDN Planning > Plan
setup > Load setup from file...**. The exercises use the plugin's open-source
optimizer and spatially varying value or effectiveness data so the selected
locations reflect the stated planning objective.

* **Prerequisites**: QGIS and a Trends.Earth version with the LDN Planning tab
  and setup-file loader. See :ref:`tut_ldn_planning` for the controls.
* **Internet access**: Required for the initial data and boundary downloads.
  Optimization runs locally.
* **Outputs**: An editable setup, allocation map, assumed scenario land-cover
  band where configured, and report for each exercise.
* **Suggested sequence**: Complete common preparation once per country, then
  start with its first exercise. Allow extra time for national raster processing;
  the solver has a 600-second limit, and the full task may take longer.

.. warning::
   These exercises illustrate planning with simplified assumptions. National
   commitments motivate the questions, and the modeled treatment areas are
   proxies for the commitments' outcome measures. Costs, effectiveness, budgets,
   response rates, assumed land-cover transitions, and geographic and land-cover
   scopes are illustrative. Assessing progress
   toward national commitments requires official targets, locally verified
   data, and documented outcome measurements. Default land-cover classes are
   too broad to identify dry forest, managed pasture, native grassland,
   abandoned mines, or legal forest boundaries.

National commitments and the training translation
-------------------------------------------------

The `UNCCD Colombia target dashboard
<https://data.unccd.int/country-ldntargets?country=COL>`_ lists dry-forest
conservation of 22,000 ha by 2030, a 10,000 ha agroforestry/silvopastoral
intervention on pasture, and an 800 ha agroforestry/agrosilvopastoral intervention
in Santander and Boyaca. Other listed commitments concern the Sinu catchment,
Sucre aquifer recharge areas, La Mojana, Antioquia, and Orinoquia. The exercises
use the first three quantities to motivate avoiding and reversing degradation
and to explore competing objectives. The training exercises do not directly
model those targets. Each exercise uses proxy areas within the package's
coverage; representing the projects requires their boundaries and suitability
data.

The `UNCCD Kenya target dashboard
<https://data.unccd.int/country-ldntargets?country=KEN>`_ lists neutrality by 2030
relative to 2015 plus a 9% national net improvement; catchment-specific
commitments include a 16.7% net improvement in Tana River. It also lists a 16%
net productivity increase on declining forest, shrub/grassland and cropland;
5.1 million ha of forest-cover interventions; a cropland SOC increase of
319,626 tonnes; halting forest conversion; and rehabilitation of abandoned
mining and quarrying areas. The exercises address SLM, competing forest-protection objectives,
budget-limited recovery, and prioritization by existing SOC stock. Kenya 1's
16% area quota and Kenya 3's response assumptions are training analogues, not
measures of the national productivity or net-improvement commitments.
Assessing those commitments requires country-appropriate response data,
BAU-risk estimates, and monitoring.

Sources were consulted on 7 December 2026. Follow the dashboards from the
`Colombia country page <https://www.unccd.int/countries/colombia>`_ and
`Kenya country page <https://www.unccd.int/countries/kenya>`_ for current
commitments. Check dashboard entries for duplication and overlap before
summing commitments.

Download the setups
-------------------

Each link downloads a JSON configuration for **Load setup from file...**.
Download the raster datasets separately. Loading a setup leaves the current
Trends.Earth region unchanged.

.. list-table::
   :header-rows: 1
   :widths: 15 45 40

   * - Exercise
     - Setup
     - Main lesson
   * - Colombia 1
     - :download:`Conservation <ldn-setups/colombia-01-conservation.json>`
     - Maximize existing soil carbon within a fixed treatment area
   * - Colombia 2
     - :download:`Assisted natural regeneration <ldn-setups/colombia-02-silvopastoral.json>`
     - Spatially varying effectiveness and an assumed land-cover transition
   * - Colombia 3
     - :download:`Restoration vs women on treated land <ldn-setups/colombia-03-budget.json>`
     - Trade off ANR effectiveness against resident women on treated land
   * - Kenya 1
     - :download:`SLM area quota <ldn-setups/kenya-01-productivity.json>`
     - Prioritize soil carbon under an SLM area quota
   * - Kenya 2
     - :download:`Forest carbon vs women on protected land <ldn-setups/kenya-02-forest.json>`
     - Trade off existing soil carbon against resident women on protected land
   * - Kenya 3
     - :download:`Recovery and prevention budget <ldn-setups/kenya-03-budget.json>`
     - Budget-limited recovery and prevention

.. _ldn_country_preparation:

Common preparation
------------------

1. Download the appropriate **Trends.Earth LPD** package:

   * `Colombia SDG package
     <https://data.trends.earth/unccd_reporting/2016-2023/packages/COL_GeoBoundaries_SDG15_TrendsEarth-LPD-5_UNCCD-legend.tar.gz>`_
     (about 428 MB compressed).
   * `Kenya SDG package
     <https://data.trends.earth/unccd_reporting/2016-2023/packages/KEN_GeoBoundaries_SDG15_TrendsEarth-LPD-5_UNCCD-legend.tar.gz>`_
     (about 898 MB compressed).

   The packages use the **tar.gz** archive format. Extract the whole archive
   into a separate folder for each country. The VRT files reference TIFF tiles,
   so keep them together and retain the extracted folder after import.
   See :doc:`../downloads/index` for alternatives and CC BY 4.0 attribution.

2. In **Datasets**, open the import menu and choose **Load existing
   Trends.Earth output file...**. Select the extracted
   **sdg-15-3-1-summary.json**. Check that the imported dataset has the
   expected country and bands. The competing-objective examples require
   the refreshed package with per-hectare population density values.

3. Use **Change region** to select that country, all regions, with
   **geoBoundaries** boundaries and no buffer, matching the package. Check
   the country outline against the raster. A changed boundary release may
   require a matching custom outline. Input selectors check raster-footprint
   coverage against the AOI polygon. Keep the selected country unchanged while
   loading and preparing its setup.

   The Colombia package covers the mainland boundary used for its
   preparation. Offshore areas outside the raster extent, including
   San Andres and Providencia, are excluded from these exercises. Record the
   package coverage when interpreting results.

4. Download an exercise's setup. In **LDN Planning**, use the settings menu
   beside **Active setup > Load setup from file...** and select that JSON.
   The template adopts the current area on loading because it has no saved
   area fingerprint. Confirm the **Setup area** before continuing.

   Setups refer to package bands by dataset ID and band number. Both change
   when a package is republished, and differ for your own datasets. If the
   setup uses a dataset that is not available, **Reassign missing datasets**
   opens after loading. For each missing dataset, choose the imported
   package under **Replacement dataset**. Bands are preselected by matching
   their saved name, year, type and units. Check that each reference says
   **Matches**; a **Check** note names the metadata that differs, such as
   population units from an older package storing counts per pixel. Then
   press **Reassign**. Targets and objectives stay linked to the reassigned
   value layers, and every land-cover filter moves to the new targeting band.
   Classes absent from the new legend are removed and listed. To reopen the
   dialog later, for example after importing the package, choose **Reassign
   missing datasets...** in the same settings menu.

   For Colombia 2 and 3, also download the `Colombia ANR effectiveness
   raster
   <https://s3.dualstack.us-east-1.amazonaws.com/data.trends.earth/examples/colombia-anr-effectiveness.tif>`_.
   For the ANR
   intervention, open **Edit**, browse to the downloaded TIFF in
   **Effectiveness raster**, and select **1** in the **Band number** dropdown.
   For Kenya 3, use the
   `Kenya ANR effectiveness raster
   <https://s3.dualstack.us-east-1.amazonaws.com/data.trends.earth/examples/kenya-anr-effectiveness.tif>`_
   in the same way. These single-band
   rasters store natural-regeneration probability as a 0–1 effectiveness
   multiplier at approximately 280 m resolution. The Kenya raster has data
   only within the source layer's tropical-forest coverage; nodata pixels are
   not eligible for ANR. Both are derived from Williams et al. (2023), CC BY
   4.0; see the :ref:`ldn_anr_data` attribution.

5. In **Prepare inputs > Classify land...**, choose the imported
   **SDG 15.3.1 Indicator (status)** ending in 2023. Add the matching
   **5-class productivity dynamics** input for the latest reporting period.
   Leave custom risk blank. Run the classification and inspect the ARR and
   assignment-reason maps. The status supplies Reverse; productivity class 3
   identifies Reduce among non-degraded pixels. Other valid non-degraded
   pixels become Avoid.

   Keep this ARR dataset for the other exercises in the same country.
   Colombia 3 and Kenya 3 also use Reduce classifications. With custom risk
   left blank, prepare the matching LPD to identify Reduce pixels for those
   exercises.

6. Select the ARR in **Prepare inputs**. Select the imported three-class
   **SDG 15.3.1 Indicator**, baseline **2001-2015**, as the baseline reference
   where required. Confirm the dates populated from the selected bands match
   their metadata.
   Keep **Target year = 2030**, **Breakdown = None**, and jurisdictions off
   for the first run.

7. Confirm **Land cover for targeting** uses the imported package's
   **Land cover, 2022** band. Band numbers differ between package versions,
   so identify bands by name and year. Use the **Land Productivity Dynamics**
   band for 2008–2023, the **SDG 15.3.1 Indicator (status)** band reporting
   to 2023, the **SDG 15.3.1 Indicator** baseline band for 2001–2015,
   **Soil organic carbon** for 2022, and the female **Population** band for
   2023. For the population band, verify the female sex type and units
   (people per hectare) in the imported dataset. The packages are being
   updated to store population as per-hectare densities. Re-import a package
   whose population band still reports people per pixel.

   If the targeting layer says **Unavailable**, use **Reassign missing
   datasets...** (step 4). Choosing another band in **Land cover for
   targeting** also offers to move every intervention's land-cover filter
   to it. Confirm the kept classes against that dataset's legend.

8. Open each intervention's **Show on map** preview. Confirm its eligible
   area is nonzero and is sufficient for any hard minimum. All templates
   start without exclusions or saved regions. Only the specified land-cover
   classes are eligible; water and artificial land are excluded. **Grassland**
   is a coarse pasture/rangeland proxy. Identify native grasslands and review
   ecological suitability before considering tree planting. Imported or drawn
   polygon scopes can further restrict an intervention, target or objective to
   a project area, administrative unit, or catchment.

9. Run **Optimize and run plan**. Under **Completed runs**, open the report
   and allocation map. Record achieved amounts, target denominators, shared
   allocation areas, total cost, unspent budget, and the solver's completion
   status. Colombia 2 and 3 also produce an assumed scenario land-cover band.
   Check that the solver completed, hard targets are feasible or their
   shortfalls are reported, and eligible area is nonzero.

The setups contain no ARR job IDs, baseline selections, or local raster paths.
Select ARR and baseline after each import. The targeting land cover and the
SOC and female population value layers refer to package bands, with each
band's name, year, type and units saved for reassignment. No local file
paths are saved. The female
population band is a per-hectare density, and the reported objective value is
the estimated number of women living on treated pixels. The ANR effectiveness
raster is a separate download that users select on the relevant intervention.
Save your configured setup with **Save setup to file...** for later use on
your installation.

All costs below use arbitrary **training cost units per km²**. Base
effectiveness, response estimates, and transition destinations are illustrative
unless a downloaded effectiveness raster supplies spatially varying values.
**Prefer compact intervention areas** is unchecked in these examples.

.. _ldn_colombia_conservation:

Colombia 1: conserve the highest-carbon tree cover
--------------------------------------------------

**Question:** Which 22,000 ha of eligible tree-covered land have the highest
existing soil organic carbon (SOC) stock?

**Policy motivation:** Colombia's 22,000 ha dry-forest conservation target.
The setup uses tree cover in the package as a broad proxy; the land-cover
class does not identify dry forest.

1. Load **colombia-01-conservation.json** and complete
   :ref:`ldn_country_preparation`.
2. The setup targets exactly **22,000 ha** of **Avoid / Tree-covered** land,
   using the package's **Soil organic carbon, 2022** band as the
   maximization objective. The SOC layer is existing stock in t C/ha.
3. Run and check that the target is feasible and met, and that the report
   records an SOC total. The map should select the highest-SOC eligible cells
   within the planning model's resolution.

**Interpretation:** This ranks existing SOC stock on conserved land. It does
not estimate avoided emissions or avoided deforestation. Dry-forest
identification and legal availability require vetted local data.

.. _ldn_colombia_silvopastoral:

Colombia 2: assisted natural regeneration
-----------------------------------------

**Question:** Where can assisted natural regeneration (ANR) most cheaply
achieve 6,000 effectiveness-weighted hectares?

**Policy motivation:** Colombia's listed 10,000 ha pasture-based restoration
commitment. This national exercise is a spatial proxy, not a project design.

1. Download the Colombia ANR effectiveness raster below. Load
   **colombia-02-silvopastoral.json** and complete
   :ref:`ldn_country_preparation`.
2. Edit **Assisted natural regeneration on eligible open land**. Set
   **Effectiveness raster** to the downloaded ``colombia-anr-effectiveness.tif``
   and select **1** in the **Band number** dropdown. The raster's 0–1 values
   estimate regeneration probability. Base effectiveness is 100%; base cost
   is 5 training units/km².
   The setup assumes allocated pixels transition to **Tree-covered**.
3. Run the **At least 6,000 ha** target with the
   **Effective area** accounting method, at
   lowest cost. Check the achieved effective area, treated area, actual cost,
   and that the allocation is restricted to eligible Reverse/tree-cover
   transition pixels.

The regeneration probability is a modeled potential, not a guarantee of
establishment. The assumed transition applies to all allocated pixels; it is
not probability-weighted. Validate pasture suitability, native grasslands,
tenure, and the restoration design locally.

.. _ldn_colombia_budget:

Colombia 3: restoration success vs women on treated land
--------------------------------------------------------

**Question:** Under a limited budget, how does the plan trade off
effectiveness-weighted ANR area against the number of resident women living on
treated land?

**Policy motivation:** Colombia's agricultural SLM and pasture-restoration
commitments motivate a portfolio exercise. The objective values and budget
are training assumptions, not national targets.

1. Download the Colombia ANR effectiveness raster and load
   **colombia-03-budget.json**. Complete :ref:`ldn_country_preparation`.
2. Set **Effectiveness raster** on the ANR intervention to the downloaded
   ``colombia-anr-effectiveness.tif`` and choose band **1**. The setup includes
   **Reduce** SLM and **Reverse** ANR on Grassland/Cropland; ANR assumes the
   destination **Tree-covered**. Its two maximize objectives are
   effectiveness-weighted ANR area and the female population on pixels
   treated by either intervention. Population is read from the package's
   2023 female population density band (people/ha).
3. Under **Objectives**, keep **Combine objectives: Weighted sum**, with both
   weights at **1**, and run **Most benefit** with a **300** training-unit
   budget. Compare both
   objective values and **Share of best** in the report. The weighted run
   normalizes each objective against its own best and balances their
   contributions; inspect the allocation map to see where the budget went.
4. For a priority-based alternative, change **Combine objectives** to **In
   listed order**. Leave ANR effectiveness first, set **Objective tolerance**
   to **10%**, and run again. Compare the women's objective value and map with
   the weighted run. This asks how much resident-women value is available
   while keeping ANR effectiveness within 10% of its best achievable value.

The population measure counts estimated resident women on treated pixels; it
does not identify project beneficiaries, gender outcomes, or who uses the
land. Costs, effectiveness, and transitions are illustrative. Verify
suitability, tenure, native grasslands, and project boundaries before using
these results for planning.

.. _ldn_kenya_productivity:

Kenya 1: prioritize soil carbon under an SLM area quota
-------------------------------------------------------

**Question:** Which 16% of eligible SLM land has the highest existing SOC
stock?

**Policy motivation:** Kenya's productivity-improvement commitment motivates
an SLM exercise. This example ranks existing SOC as a spatial training proxy;
it does not model productivity response or assess national progress.

1. Load **kenya-01-productivity.json** and complete
   :ref:`ldn_country_preparation` for Kenya.
2. The setup applies SLM to **Reduce and Reverse** land in Tree-covered,
   Grassland, and Cropland. It constrains treatment to exactly **16% of
   eligible area** and maximizes **Soil organic carbon, 2022**.
3. Run and check the percentage target, selected area, SOC total, and map.
   The allocation should select the highest-SOC eligible cells available to
   the optimizer.

The SOC total is existing stock, not an estimate of additional carbon
sequestration or productivity improvement. Interpreting the national
commitment requires a validated response model and monitoring.

.. _ldn_kenya_forest:

Kenya 2: forest carbon vs women living on protected land
--------------------------------------------------------

**Question:** Under a 30% forest-treatment cap, how does the allocation trade
off existing soil carbon against the number of resident women living on
protected tree-covered pixels?

**Policy motivation:** Kenya's commitment to halt forest conversion by 2030.
The cap is an illustrative training assumption. Women living on protected
pixels is a spatial population measure, not a measure of forest dependence or
pressure.

1. Load **kenya-02-forest.json** and select the Kenya inputs.
2. The setup protects **Avoid and Reduce** Tree-covered land. In **Targets**,
   it caps treatment at **30% of eligible area**. In **Objectives**, it maximizes
   existing 2022 SOC and 2023 female population density (people/ha).
3. Run **Most benefit** with **Combine objectives: Weighted sum** under
   **Objectives** and both weights at **1**. Compare each objective's value and **Share of best** in
   the report, and inspect the allocation map.
4. For a priority-based alternative, change **Combine objectives** to **In
   listed order**. SOC is first; set **Objective tolerance** to **10%** and run
   again. Compare the women's objective value and the map with the weighted
   run. This shows how much resident-women value can be gained while keeping
   SOC within 10% of its best achievable value.

The population measure counts estimated resident women on protected pixels.
It does not indicate proximity to settlements, forest use or dependence,
pressure on forests, beneficiaries, or gender outcomes. Those questions
require suitable separate data, such as settlement-distance layers or
forest-use surveys. Existing SOC is not avoided emissions or incremental
sequestration, and tree cover needs local verification against legal forest
definitions.

.. _ldn_kenya_budget:

Kenya 3: budget-limited recovery and prevention
-----------------------------------------------

**Question:** How does a fixed budget allocate Reduce and Reverse treatment
when eligible land and modeled benefits vary across the landscape?

**Policy motivation:** Kenya's net-improvement and SLM commitments motivate
a budget portfolio exercise, but these illustrative quantities are not a
national assessment.

1. Load **kenya-03-budget.json** and select the Kenya inputs.
2. The setup uses **Reduce** (70%, cost 2/km²) and **Reverse** (60%, cost
   5/km²), both on Tree-covered, Grassland, or Cropland. It includes
   illustrative SOC response targets and a maximize objective on existing
   2022 SOC stock.
3. Run **Best progress toward targets within a budget**, with **10,000**
   training units. Check each target's achievement or shortfall, budget,
   modeled SOC response, and existing-SOC value in the report.

Response rates, target values, and costs are assumptions for this exercise.
The existing-SOC objective does not measure new carbon gains. Catchment
analysis requires vetted boundaries; a net-vs-BAU assessment additionally
requires a country-specific baseline and risk layer.

.. _ldn_anr_data:

ANR effectiveness rasters and attribution
-----------------------------------------

Download and use the single-band effectiveness raster for the matching
country:

* `Colombia ANR effectiveness
  <https://s3.dualstack.us-east-1.amazonaws.com/data.trends.earth/examples/colombia-anr-effectiveness.tif>`_
  (~44 MB)
* `Kenya ANR effectiveness
  <https://s3.dualstack.us-east-1.amazonaws.com/data.trends.earth/examples/kenya-anr-effectiveness.tif>`_
  (~5 MB)

Both files are Cloud Optimized GeoTIFFs with internal overviews, so they
preview quickly in QGIS without building pyramids.

These are cropped and resampled training derivatives of the 30 m natural
regeneration probability data from Williams et al. (2023), `The potential for
natural forest regeneration in tropical regions
<https://doi.org/10.5281/zenodo.7428804>`_, CC BY 4.0. The TIFF values are
probabilities from 0 to 1, averaged to approximately 280 m cells; they are
intended as effectiveness multipliers, not costs or guaranteed outcomes.
Country bounding boxes are used for compact downloads. The Kenya source has
incomplete coverage outside tropical forest biomes, and nodata excludes those
pixels from an intervention using the raster. Download the matching country's
file and choose band 1 in the intervention editor.

The rasters can be regenerated with
``docs/scripts/prepare_anr_effectiveness.py``. Source data attribution:
Williams, B. et al. (2023), Zenodo record 7428804,
https://doi.org/10.5281/zenodo.7428804, CC BY 4.0.

The competing-objective examples also use the female component of the
sex-disaggregated population density layer included in the national packages.
This layer is produced by the UNCCD from publicly available
`WorldPop <https://www.worldpop.org>`_ data and is licensed CC BY 4.0; see
:doc:`../datasets/input_data` for dataset context. It represents modeled
population distribution, not observed project beneficiaries.

Troubleshooting and recording a training result
-----------------------------------------------

* **Unavailable targeting layer or value layer**: Import the package job JSON,
  then choose **Reassign missing datasets...** in the setup settings menu and
  select the imported package. Editing an unavailable value layer also offers
  to choose a replacement dataset.
* **Population values appear implausibly large**: Confirm the imported
  population band reports values in people per hectare. Older imports may
  still contain counts per pixel; re-import the refreshed package.
* **No ARR in the list**: Confirm its footprint covers the setup area and
  select the correct country's completed ARR classification.
* **No eligible Reduce land**: Check the LPD input, assignment reasons, and
  overlap between Reduce and the intervention's land-cover classes.
* **An infeasible hard target**: Inspect eligible area, accounting method, and
  exclusions. Label any reduced target as a training assumption in a clearly
  renamed copy.
* **A large or slow model**: Start without SOC or jurisdictions, as the
  supplied setups do. For a smaller-area practice run, choose a real
  subnational area, adopt it explicitly, and scale absolute hectare targets
  as documented local training assumptions. Keep percentage denominators
  explicit. Interpret results for the selected area; national target assessment
  requires national coverage and appropriate outcome measures.
* **A solver timeout or resource guard**: Read the diagnostic and confirm a
  successful solver status before interpreting an allocation. See
  :ref:`tut_ldn_planning` before increasing limits or adding compactness.

For each run, record the input package and band years, setup area, ARR inputs,
assumptions, eligible area, target denominator, achievement/shortfall,
objective value, cost/budget, and solver status.
Retain the original completed run and export the edited setup separately.
For observed gains/losses and like-for-like counterbalancing, use the observed
counterbalancing workflow described in :ref:`tut_ldn_planning`. The examples
above model projected treatment allocations.
