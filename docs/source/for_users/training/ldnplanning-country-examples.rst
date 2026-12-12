.. _tut_ldn_country_examples:

LDN planning examples: Colombia and Kenya
=========================================

These six exercises use downloadable setups and the public Trends.Earth
national SDG 15.3.1 packages. Load each setup using **LDN Planning > Plan
setup > Load setup from file...**. The exercises use the plugin's open-source
optimizer; additional cost and risk datasets are optional.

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
use the first three quantities to teach avoiding and reversing degradation, and
competing demands on a budget. Each exercise uses proxy areas within the
package's coverage; representing the projects requires their boundaries and
suitability data.

The `UNCCD Kenya target dashboard
<https://data.unccd.int/country-ldntargets?country=KEN>`_ lists neutrality by 2030
relative to 2015 plus a 9% national net improvement; catchment-specific
commitments include a 16.7% net improvement in Tana River. It also lists a 16%
net productivity increase on declining forest, shrub/grassland and cropland;
5.1 million ha of forest-cover interventions; a cropland SOC increase of
319,626 tonnes; halting forest conversion; and rehabilitation of abandoned
mining and quarrying areas. The exercises address SLM, forest protection,
budget-limited recovery, and outcome-response modeling. Kenya 1 includes a
productivity-index response exercise, and Kenya 3 includes a soil-carbon
response goal. Both response rates are training assumptions. The 16% SLM goal
measures treated area, and the 9% goal measures effectiveness-weighted
reverse area. National productivity and net-improvement assessment requires
country-appropriate response data, BAU-risk estimates, and monitoring.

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
     - A minimum area at lowest cost
   * - Colombia 2
     - :download:`Silvopastoral proxy <ldn-setups/colombia-02-silvopastoral.json>`
     - Treated area and an assumed land-cover transition
   * - Colombia 3
     - :download:`Agricultural budget <ldn-setups/colombia-03-budget.json>`
     - Shortfall when the budget cannot meet every target
   * - Kenya 1
     - :download:`SLM area proxy <ldn-setups/kenya-01-productivity.json>`
     - Percentage denominators and productivity-response goals
   * - Kenya 2
     - :download:`Forest protection <ldn-setups/kenya-02-forest.json>`
     - Benefit maximization under a hard area cap; optional SOC ranking
   * - Kenya 3
     - :download:`Recovery budget <ldn-setups/kenya-03-budget.json>`
     - Recovery, prevention, and an SOC-response goal

.. _ldn_country_preparation:

Common preparation
------------------

1. Download the appropriate **Trends.Earth LPD** package:

   * `Colombia SDG package
     <https://data.trends.earth/unccd_reporting/2016-2023/packages/COL_GeoBoundaries_SDG15_TrendsEarth-LPD-5_UNCCD-legend.tar.gz>`_
     (about 428 MB compressed).
   * `Kenya SDG package
     <https://data.trends.earth/unccd_reporting/2016-2023/packages/KEN_GeoBoundaries_SDG15_TrendsEarth-LPD-5_UNCCD-legend.tar.gz>`_
     (about 167 MB compressed).

   The packages use the **tar.gz** archive format. Extract the whole archive
   into a separate folder for each country. The VRT files reference TIFF tiles,
   so keep them together and retain the extracted folder after import.
   See :doc:`../downloads/index` for alternatives and CC BY 4.0 attribution.

2. In **Datasets**, open the import menu and choose **Load existing
   Trends.Earth output file...**. Select the extracted
   **sdg-15-3-1-summary.json**. Check that the imported dataset has the
   expected country and bands.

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

5. In **Prepare inputs > Classify land...**, choose the imported
   **SDG 15.3.1 Indicator (status)** ending in 2023. Add the matching
   **5-class productivity dynamics** input for the latest reporting period.
   Leave custom risk blank. Run the classification and inspect the ARR and
   assignment-reason maps. The status supplies Reverse; productivity class 3
   identifies Reduce among non-degraded pixels. Other valid non-degraded
   pixels become Avoid.

   Keep this ARR dataset for the other exercises in the same country.
   Colombia 3 and Kenya 3 include Reduce-only interventions. With custom risk
   left blank, prepare the matching LPD to identify Reduce pixels for those
   exercises.

6. Select the ARR in **Prepare inputs**. Select the imported three-class
   **SDG 15.3.1 Indicator**, baseline **2001-2015**, as the baseline reference
   where required. Confirm the dates populated from the selected bands match
   their metadata.
   Keep **Target year = 2030**, **Breakdown = None**, and jurisdictions off
   for the first run.

7. Confirm **Land cover for targeting** uses the imported package's
   **Land cover, 2022** band. For these verified packages, it is band **45**;
   the latest LPD is band **41**, the latest SDG status is band **56**, and
   the baseline indicator is band **1**. Prefer the band names and recorded
   years when inspecting another package version. The setups retain these
   targeting references:

   * Colombia job ID: ``d6af6345-c4b6-4cdb-9fc9-e451b37a87ca``.
   * Kenya job ID: ``1f690d90-0b5a-4ec9-b54e-58da73d6f3b7``.

   These public dataset IDs identify the land-cover band across installations.
   If the targeting layer says **Unavailable**, first check that you imported
   the full job JSON from the specified package. If using a different package,
   select its correct land-cover band and reopen **Applies to > Choose areas
   and filters...** in **every intervention** to reselect the intended classes
   and save. Confirm the selected classes against that dataset's legend.

8. Open each intervention's **Show on map** preview. Confirm its eligible
   area is nonzero and is sufficient for any hard minimum. All templates
   start without exclusions or saved regions. Only the specified land-cover
   classes are eligible; water and artificial land are excluded. **Grassland**
   is a coarse pasture/rangeland proxy. Identify native grasslands and review
   ecological suitability before considering tree planting. Imported or drawn
   polygon scopes can further restrict an intervention or goal to a project
   area, administrative unit, or catchment.

9. Run **Optimize and run plan**. Under **Completed runs**, open the report
   and allocation map. Record achieved amounts, target denominators, shared
   allocation areas, total cost, unspent budget, and the solver's completion
   status. Colombia 2 also produces an assumed scenario land-cover band.
   Check that the solver completed, hard targets are feasible, and eligible
   area is nonzero. With uniform costs, many allocations can be equally good.

The setups contain no ARR job IDs, baseline selections, or local raster paths.
Select ARR and baseline after each import. Land-cover filters are preconfigured
for the specified public packages. Kenya 1 and Kenya 3 include illustrative
per-hectare response assumptions that are editable on each intervention.
Value layers such as observed SOC stocks can be added locally; their source
paths are installation-specific. Save your configured setup with **Save setup
to file...** for later use on your installation.

All costs below use arbitrary **training cost units per km2**. Effectiveness is
an illustrative fraction. Response estimates and transition destinations are
also illustrative. **Prefer compact intervention areas** is unchecked in
these examples to keep the first optimization simple.

.. _ldn_colombia_conservation:

Colombia 1: conservation at lowest cost
---------------------------------------

**Question:** What is the cheapest allocation that treats 22,000 ha of
eligible tree-covered land?

**Policy motivation:** Colombia's 22,000 ha dry-forest conservation target.
The setup uses tree cover within the package's area as a broader proxy.
Identifying dry forest requires an additional vetted dry-forest layer.

1. Load **colombia-01-conservation.json** and complete
   :ref:`ldn_country_preparation`.
2. Review **Conserve tree-covered land**: ARR **Avoid**, land cover
   **Tree-covered**, effectiveness **90%**, cost **1/km2**.
3. Review the goal: **Area**, **At least 22,000 ha**, **Treated area**.
   Run objective: **Meet all targets at lowest cost**, no budget.
4. Run and check the allocation contains only eligible Avoid/tree-cover
   pixels. The report should meet the area target if sufficient eligible
   land exists. Treating exactly 22,000 ha costs **220** training units;
   discrete allocation or solver tolerances may cause small differences.
5. Save a second setup, import a locally reviewed dry-forest polygon through
   the intervention's **Applies to**, and rerun. Compare eligibility, target
   feasibility, and the resulting map. Use a validated ecological dry-forest
   boundary for this filter.

**Interpretation:** The output identifies locations for assumed conservation
treatment. Estimating avoided deforestation requires evidence about future
forest loss and treatment effects.

**Discussion:** Which land is legally available? Is protection already
funded? Would excluding existing conservation areas change the question?

.. _ldn_colombia_silvopastoral:

Colombia 2: silvopastoral Reverse actions and effectiveness
-----------------------------------------------------------

**Question:** How does counting treatment versus assumed effective treatment
change the land and cost needed?

**Policy motivation:** The listed 10,000 ha pasture-based agroforestry,
silvopastoral, and agrosilvopastoral intervention.

1. Load **colombia-02-silvopastoral.json**, select the prepared Colombia ARR
   and baseline, and check targeting land cover.
2. Review the intervention: **Reverse** only, **Grassland** only,
   effectiveness **60%**, cost **5/km2**. Verify pasture suitability,
   tenure, and silvopastoral design separately. The setup assigns the
   **Tree-covered** class as an assumed destination for allocated pixels.
3. Run the **At least 10,000 ha**, **Treated area** goal at lowest cost.
   Its nominal cost is **500** training units. At the assumed 60%
   effectiveness, 10,000 ha treated represents 6,000 ha of
   effectiveness-weighted treatment. Observed improvement requires monitoring.
4. Save this run. In a separate editable setup, change the goal's
   **Counting method** to **Effectiveness-weighted area**, leaving the
   amount at 10,000 ha. Rerun.
5. If sufficient land is eligible, the second plan needs approximately
   **16,666.7 ha treated** and **833.3** training cost units.
   Check both amounts in the report.

**Interpretation:** The second goal illustrates sensitivity to the counting
method. The scenario land-cover band shows the configured Grassland-to-
Tree-covered assumption on allocated pixels. Monitoring is needed to evaluate
land-cover changes and successful establishment.

**Discussion:** What evidence supports the effectiveness assumption? Which
native grasslands should be excluded before planning silvopastoral treatment?

.. _ldn_colombia_budget:

Colombia 3: an agricultural portfolio under a tight budget
-----------------------------------------------------------

**Question:** Which targets can be approached when the available budget is
smaller than their combined treatment cost?

**Policy motivation:** Colombia's agricultural SLM and degraded-pasture
commitments. The 800 ha goal is a national training analogue of the
Santander/Boyaca project and uses a nationwide proxy area.

1. Load **colombia-03-budget.json** and select the Colombia inputs.
2. Inspect both interventions:

   * **SLM**: Reduce on Grassland/Cropland, 70% effectiveness, cost 2/km2.
   * **Reverse**: Reverse on Grassland, 60%, cost 5/km2.

3. Inspect the treated-area targets: **800 ha SLM** and **10,000 ha
   reverse**. The run objective is **Best progress toward targets within
   a budget**, with a **300** training-unit budget.
4. Run. The nominal combined cost of meeting both targets is **516**
   training units, so both cannot be fully met within 300. Check the budget
   is respected and that the report explicitly shows shortfall.
   Use the target-progress diagnostics to see how the optimizer distributes
   the budget among goals.
5. Save a second setup with budget **600** and rerun. Both targets should
   be feasible if their eligible areas are sufficient; there are no
   maximization objectives requiring the remaining budget to be spent.
6. Add vetted project boundaries to each intervention's **Applies to** and
   compare again. Use the projects' verified polygons to represent their
   geography.

**Interpretation:** The report quantifies progress and shortfall within the
available budget. Review eligible Reduce area and geographic constraints when
targets remain unmet.

**Discussion:** How would different costs or locally justified priorities
change the portfolio? Which constraints should remain hard limits?

.. _ldn_kenya_productivity:

Kenya 1: SLM with a percentage-of-eligible-area target
-------------------------------------------------------

**Question:** How much does it cost to treat 16% of eligible at-risk and
degraded land?

**Policy motivation:** Kenya's 16% net productivity improvement commitment
for declining forest, shrub/grassland, and cropland. The setup pairs its
treatment-area practice goal with a separate, illustrative productivity-index
response goal.

1. Load **kenya-01-productivity.json** and complete
   :ref:`ldn_country_preparation` for Kenya.
2. Check **SLM** applies to ARR **Reduce and Reverse**, with land cover
   **Tree-covered, Grassland, and Cropland**, 60% effectiveness and
   cost **3/km2**. Its assumed productivity response is **0.1 index points
   per treated hectare by the target year**, entered on the intervention.
3. In the outcome goal, choose **Productivity gain (index points, by target
   year)** and set **At least 10**. At the configured response rate, 100
   treated hectares produce 10 index points. The setup also requires **At
   least 16% of eligible area**, counted as **Treated area**. Run at lowest
   cost and verify both denominators and achieved values in the report.
4. Record eligible area ``E`` in km2. The nominal treatment is ``0.16 * E``
   and nominal cost ``3 * 0.16 * E`` when the area target determines the
   allocation. The outcome goal may require additional treatment; compare both
   achieved goals and cost.
5. In a copy, change the unit to **% of selected area** while keeping 16%.
   Compare the target amount and feasibility; the denominator now includes
   the wider selected area, including land outside the eligible classes.

**Interpretation:** The 16% result measures treated land. The response goal
sums the assumed index-point response over treated hectares. Its input rate and
target are training values; interpreting the national productivity target
requires a validated productivity-response model and monitoring.

**Discussion:** How do missing data, exclusions, or changing the selected
area affect each denominator?

.. _ldn_kenya_forest:

Kenya 2: forest protection with an area cap
--------------------------------------------

**Question:** What benefit can be maximized if only 30% of eligible
tree-covered land can be treated?

**Policy motivation:** Kenya's commitment to halt forest conversion by 2030.
The 30% cap is an illustrative training assumption.

1. Load **kenya-02-forest.json** and select the Kenya inputs.
2. Review protection on **Avoid and Reduce**, restricted to
   **Tree-covered** land, 90% effectiveness, cost **1/km2**.
3. Inspect the **At most 30% of eligible area** hard limit and the
   **Maximize effectiveness-weighted protected area** objective.
   Run settings use **Most benefit** with no budget.
4. Run. The optimizer should approach the cap when eligible land exists,
   never exceed it beyond reported numerical tolerance, and maximize the
   area objective. Differentiating forest locations by ecological value
   requires a value layer.
5. Repeat with a 10% cap and compare achieved benefit and cost.

**Interpretation:** Tree-covered pixels need local verification against legal
forest definitions. Assessing forest conversion and gains from afforestation
or agroforestry requires additional land-cover and outcome monitoring.

Optional extension: rank protection by existing soil carbon
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

1. In a copy of Kenya 2, choose **Add value layer...** and select the public
   package's **Soil organic carbon, 2022** band (band **49** in this package).
   Choose **Amount per hectare**, total unit **t C**, and **32 value classes**.
   Inspect the value range and valid-data coverage.
2. Edit the maximization goal: change **Measure** from Area to the new SOC
   value layer and **Counting method** to **Treated area**. Keep the
   30% area-cap goal unchanged.
3. Rerun. Check the area cap and the SOC total reported for selected pixels.
   Missing SOC values remove land from eligibility; compare valid area and
   denominators before attributing differences to better prioritization.
4. Compare the selected map and captured existing carbon with the area-only
   run. Save the configured setup locally.

This exercise ranks **existing SOC stock on treated land**. Estimating
additional sequestration, avoided emissions, or progress toward Kenya's
**319,626-tonne cropland SOC increase** commitment requires cropland targeting
and a defensible incremental SOC response model.

.. _ldn_kenya_budget:

Kenya 3: recovery and prevention under a budget
------------------------------------------------

**Question:** How does a limited budget balance assumed reverse outcomes
against treatment of land at risk?

**Policy motivation:** Kenya's national 9% net improvement commitment and
catchment-based LDN planning. This national screening exercise explores a 9%
reverse-area proxy and budget trade-offs.

1. Load **kenya-03-budget.json** and select the Kenya inputs.
2. Review **Reduce** (70%, cost 2/km2) and **Reverse** (60%, cost 5/km2),
   both restricted to Tree-covered/Grassland/Cropland. The setup assigns
   expected SOC gains of **0.05 t C/ha** to Reduce and **0.2 t C/ha** to
   Reverse by the target year.
3. Inspect the three targets:

   * Reverse effectiveness-weighted area equal to **9% of selected
     area**, counting only Reverse.
   * Treatment of **16% of eligible Reduce area**, counting only Reduce.
     This percentage is an illustrative prevention assumption.
   * At least **5,000 t C** of modeled SOC gain across Reduce and Reverse.
     The response rates and target are illustrative.

4. Run **Best progress toward targets within a budget**, budget **10,000**
   training units. Record the achieved area and SOC amounts, denominators, and
   shortfalls.
   At 60% effectiveness, a 9%-of-selected-area reverse target would
   nominally require treating 15% of selected area, all of which must also
   be eligible for Reverse.
5. Compare a second run with twice the budget. Check total cost remains
   bounded; targets with insufficient eligible land may still be unmet.
6. For a catchment exercise, import a vetted catchment polygon into the
   intervention and goal scopes. Apply the **same catchment** to both
   interventions and both goals, then review each denominator. Use verified
   catchment boundaries, such as a verified Tana River polygon, for catchment
   analyses. Kenya's 16.7% Tana commitment concerns a net outcome and requires
   corresponding outcome analysis.

**Interpretation:** The reverse goal measures effectiveness-weighted
treatment area. The SOC goal sums each intervention's per-hectare response over
the allocated area. The scenario report labels the response period and reports
shared area counted toward multiple goals.

Optional extension: set a net-improvement-vs-BAU goal
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

1. Prepare a risk raster with values in the range **0 to 1**, representing the
   assumed probability of BAU loss for each pixel. Add its path in the plan's
   **Risk layer** setting.
2. Add a goal for both **Reduce** and **Reverse**, set its direction to
   **At least**, and choose **Net improvement vs BAU** as the counting method.
   Set the amount and denominator for the intended exercise. Scope the goal by
   land type when demonstrating like-for-like accounting.
3. Run and inspect the goal denominator, land-type scope, achieved amount, and
   BAU-vs-scenario projection. The report separates reverse gains and
   risk-weighted avoided losses.

The risk raster and response assumptions define the modeled BAU contribution.
The dashboard's national net-improvement percentage needs a country-specific
baseline, denominator, risk estimate, and outcome validation before it can be
interpreted as a national assessment.

**Discussion:** What monitoring and catchment boundaries would support an
actual LDN assessment? How does like-for-like accounting shape the roles of
Avoid, Reduce, and Reverse actions across land types?

Troubleshooting and recording a training result
-----------------------------------------------

* **Unavailable targeting layer**: Import the specified package job JSON.
  With another package, reselect the targeting band and every intervention's
  class filter before running.
* **No ARR in the list**: Confirm its footprint covers the setup area and
  select the correct country's completed ARR classification.
* **No eligible Reduce land**: Check the LPD input, assignment reasons, and
  overlap between Reduce and the intervention's land-cover classes.
* **An infeasible hard target**: Inspect eligible area, counting method, and
  exclusions. Label any reduced target as a training assumption in a clearly
  renamed copy.
* **A large or slow model**: Start without SOC or jurisdictions, as the
  supplied setups do. For a smaller-area practice run, choose a real
  subnational area, adopt it explicitly, and scale absolute hectare goals
  as documented local training assumptions. Keep percentage denominators
  explicit. Interpret results for the selected area; national target assessment
  requires national coverage and appropriate outcome measures.
* **A solver timeout or resource guard**: Read the diagnostic and confirm a
  successful solver status before interpreting an allocation. See
  :ref:`tut_ldn_planning` before increasing limits or adding compactness.

For each comparison, record the input package and band years, setup area,
ARR inputs, changed assumptions, eligible area, target denominator,
achievement/shortfall, objective value, cost/budget, and solver status.
Retain the original completed run and export the edited setup separately.
For observed gains/losses and like-for-like counterbalancing, use the observed
counterbalancing workflow described in :ref:`tut_ldn_planning`. The examples
above model projected treatment allocations.
