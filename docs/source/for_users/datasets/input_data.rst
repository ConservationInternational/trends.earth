.. _input_data:

Input Data Used in Trends.Earth
=================================

|trends.earth| draws on a number of data sources. The data sets listed below are 
owned/made available by the following organizations and individuals under 
separate terms as indicated in their respective metadata.

NDVI
--------------------------------

+--------------------+-----------+---------+--------+------------------+
| Sensor/Dataset     | Temporal  | Spatial | Extent | License          |
+====================+===========+=========+========+==================+
| `AVHRR/GIMMS`_     | 1982-2015 | 8 km    | Global | `Public Domain`_ |
+--------------------+-----------+---------+--------+------------------+
| `MOD13Q1-coll6.1`_ | 2001-2024 | 250 m   | Global | `Public Domain`_ |
+--------------------+-----------+---------+--------+------------------+

.. _AVHRR/GIMMS: https://glam1.gsfc.nasa.gov
.. _MOD13Q1-coll6.1:
   https://www.earthdata.nasa.gov/data/catalog/lpcloud-mod13q1-061
.. _Public Domain: https://creativecommons.org/publicdomain/zero/1.0
.. _data:

Soil Moisture
--------------------------------

+----------------+-----------+---------------+--------+------------------+
| Sensor/Dataset | Temporal  | Spatial       | Extent | License          |
+================+===========+===============+========+==================+
| `MERRA 2`_     | 1980-2019 | 0.5° x 0.625° | Global | `Public Domain`_ |
+----------------+-----------+---------------+--------+------------------+
| `ERA I`_       | 1979-2016 | 0.75° x 0.75° | Global | `Public Domain`_ |
+----------------+-----------+---------------+--------+------------------+

.. _MERRA 2: https://gmao.gsfc.nasa.gov/reanalysis/MERRA-Land
.. _ERA I: 
   https://www.ecmwf.int/en/forecasts/datasets/reanalysis-datasets/era-interim-land

Precipitation and Drought
--------------------------------

+----------------------+-----------+-------------+---------+------------------+
| Sensor/Dataset       | Temporal  | Spatial     | Extent  | License          |
+======================+===========+=============+=========+==================+
| `GPCP v2.3 1 month`_ | 1979-2019 | 2.5° x 2.5° | Global  | `Public Domain`_ |
+----------------------+-----------+-------------+---------+------------------+
| `GPCC V6`_           | 1891-2019 | 1° x 1°     | Global  | `Public Domain`_ |
+----------------------+-----------+-------------+---------+------------------+
| `CHIRPS`_            | 1981-2024 | 5 km        | 50N-50S | `Public Domain`_ |
+----------------------+-----------+-------------+---------+------------------+
| `PERSIANN-CDR`_      | 1983-2024 | 25 km       | 60N-60S | `Public Domain`_ |
+----------------------+-----------+-------------+---------+------------------+

.. _GPCP v2.3 1 month: https://www.esrl.noaa.gov/psd/data/gridded/data.gpcp.html
.. _GPCC V6: https://www.esrl.noaa.gov/psd/data/gridded/data.gpcc.html
.. _CHIRPS:  https://www.chc.ucsb.edu/data/chirps
.. _PERSIANN-CDR: http://chrsdata.eng.uci.edu

Evapotranspiration
--------------------------------

+------------------+-----------+---------+--------+------------------+
| Sensor/Dataset   | Temporal  | Spatial | Extent | License          |
+==================+===========+=========+========+==================+
| MOD16A2GF_       | 2000-2024 | 500 m   | Global | `Public Domain`_ |
+------------------+-----------+---------+--------+------------------+

.. _MOD16A2GF:
   https://www.earthdata.nasa.gov/data/catalog/lpcloud-mod16a2gf-061

Land cover
--------------------------------

+-----------------------+-----------+---------+--------+-----------------+
| Sensor/Dataset        | Temporal  | Spatial | Extent | License         |
+=======================+===========+=========+========+=================+
| `ESA CCI Land Cover`_ | 1992-2022 | 300 m   | Global | `CC BY 4.0`_    |
+-----------------------+-----------+---------+--------+-----------------+

.. _ESA CCI Land Cover: https://cds.climate.copernicus.eu/datasets/satellite-land-cover?tab=overview
.. _CC BY 4.0: https://creativecommons.org/licenses/by/4.0/

Soil carbon
--------------------------------

+-----------------------+----------+---------+--------+-----------------+
| Sensor/Dataset        | Temporal | Spatial | Extent | License         |
+=======================+==========+=========+========+=================+
| `Soil Grids (ISRIC)`_ | Present  | 250 m   | Global | `CC by-SA 4.0`_ |
+-----------------------+----------+---------+--------+-----------------+

.. _Soil Grids (ISRIC): https://www.soilgrids.org/
.. _CC by-SA 4.0: https://creativecommons.org/licenses/by-sa/4.0

Agroecological Zones
--------------------------------

+---------------------------------------------------+----------+---------+--------+------------------+
| Sensor/Dataset                                    | Temporal | Spatial | Extent | License          |
+===================================================+==========+=========+========+==================+
| `FAO - IIASA Global Agroecological Zones (GAEZ)`_ | 2000     | 8 km    | Global | `Public Domain`_ |
+---------------------------------------------------+----------+---------+--------+------------------+

.. _FAO - IIASA Global Agroecological Zones (GAEZ): http://www.fao.org/nr/gaez/en

Administrative Boundaries
--------------------------------

+--------------------------------------------+----------+---------+--------+------------------+
| Sensor/Dataset                             | Temporal | Spatial | Extent | License          |
+============================================+==========+=========+========+==================+
| `geoBoundaries Administrative Boundaries`_ | Present  |10/50 m  | Global | `CC BY 4.0`_     |
+--------------------------------------------+----------+---------+--------+------------------+

.. note::
    The `geoBoundaries Administrative Boundaries`_ provided in Trends.Earth 
    are under the CC BY 4.0 license. The boundaries and names used, and the 
    designations used, in Trends.Earth do not imply official endorsement or 
    acceptance by Conservation International Foundation, or by its partner 
    organizations and contributors.

    If using Trends.Earth for official purposes, it is recommended that users 
    choose an official boundary provided by the designated office of their 
    country.

.. _geoBoundaries Administrative Boundaries: https://www.geoboundaries.org

Population
--------------------------------

+-------------------------------------------+-----------+---------+--------+--------------+
| Sensor/Dataset                            | Temporal  | Spatial | Extent | License      |
+===========================================+===========+=========+========+==============+
| `WorldPop`_ 100m Global Population grid   | 2000-2020 | 100 m   | Global | `CC BY 4.0`_ |
+-------------------------------------------+-----------+---------+--------+--------------+

.. note::
    The `WorldPop`_ dataset included in Trends.Earth was produced by the
    `UNCCD`_ from publicly available data layers from the WorldPop project. This
    dataset is a combination of the national-level age and sex-disaggregated
    grids produced by the WorldPop project at 100m resolution. In support of
    UNCCD National Reporting on Strategic Objectives 2 and 3, UNCCD funded the
    development of a set of global mosaics, disaggregated by sex, giving
    population counts per pixel. These layers are used within Trends.Earth to
    tabulate population exposure to drought and degradation, disaggregated by
    sex.

    These data are also available in a publicly-accessible S3 bucket
    (trends.earth-shared, in the us-east-1 region), as tiled 32-bit floating
    point GeoTiffs at 100m, 300m, and 1200m resolution, at the following
    locations on s3:

    - s3://trends.earth-shared/worldpop/100m
    - s3://trends.earth-shared/worldpop/300m
    - s3://trends.earth-shared/worldpop/1200m

.. _UNCCD: https://www.unccd.int
.. _WorldPop: https://www.worldpop.org

Restoration
--------------------------------

+-------------------------------------------------+-----------+---------+-------------------+--------------------+
| Sensor/Dataset                                  | Temporal  | Spatial | Extent            | License            |
+=================================================+===========+=========+===================+====================+
| `WePlan-Forests`_                               | 2020      | 1 km    | Tropics (25N-25S) | Not published      |
+-------------------------------------------------+-----------+---------+-------------------+--------------------+
| `Areas of Global Significance for Restoration`_ | 1992-2015 | 10 km   | Global            | `CC BY-NC-SA 4.0`_ |
+-------------------------------------------------+-----------+---------+-------------------+--------------------+
| `World Terrestrial Ecosystems`_                 | 2015      | 250 m   | Global            | `CC BY 4.0`_       |
+-------------------------------------------------+-----------+---------+-------------------+--------------------+

.. note::
    The restoration datasets are hosted by the `UN Biodiversity Lab`_ (UNBL)
    and are downloaded through its `STAC catalog`_. They are listed under the
    **Restoration** category of the **Download raw data** tool.

    - **WePlan-Forests** (v2, 2020): WePlan - Forests is a decision support
      platform for tropical and subtropical forest ecosystem restoration
      planning that aims to maximise the climate change mitigation,
      biodiversity conservation and poverty alleviation benefits arising from
      forest restoration. The project provides quantitative, spatial,
      evidence-based planning support to developing countries that are party
      to the Convention on Biological Diversity in order to facilitate the
      realisation of forest restoration pledges and targets. The platform
      consists of a user-friendly web-based interface that automates the
      technical and computing requirements of complex spatial analyses and
      allows users without spatial modelling and optimisation expertise to
      explore a broad range of results and scenarios. This project is
      developed by the Institute for Capacity Exchange in Environmental
      Decisions (formerly International Institute for Sustainability
      Australia) and International Institute for Sustainability Rio, in
      partnership with the Convention on Biological Diversity Secretariat.
      This work is generously supported by the Korea Forest Service of the
      Republic of Korea as part of the Forest Ecosystem Restoration
      Initiative, with additional financial assistance from the European
      Union. Licence: not published by WePlan-Forests (ICEED and IIS-Rio).

    - **Areas of Global Significance for Restoration** (v1, 2020): This map
      shows the preliminary results of a global prioritization analysis for
      the restoration of habitats for terrestrial species and carbon
      sequestering. Species data used in the analysis consisted in fine-scale
      distributions maps of more than 180,000 terrestrial vertebrate and plant
      species globally. These data were then refined by removing unsuitable
      areas using information on species' habitat preferences and species'
      known altitudinal limits or, where unknown, by removing
      anthropogenically modified land. Given existing biases in taxonomic
      coverage for plant species, we calculated for the analysis in total 10
      representative sets of species, containing approximately 10% of species
      of each taxonomic group. For carbon we used the combined amount of
      above-ground and below-ground biomass carbon density and vulnerable soil
      organic carbon density. The carbon-related benefit was measured by the
      amount of carbon dioxide sequestered following restoration up to a
      reference ecosystem structure in each geographical zone, considering
      above and below-ground biomass and soil carbon. This information was
      used to build the objective function of an optimization algorithm,
      selecting the top-priority currently anthropic areas in a hierarchical
      manner by setting targets ranging from 5% to 100% of the overall
      anthropic area, using the land-cover maps of the European Space Agency
      “Climate Change Initiative” (ESA CCI) land use and cover map for 2015.
      Restoration in each 5 sq km landspace is aimed at restoring the original
      distribution of natural land cover as computed from the map of 1992, the
      earliest in the ESA CCI series. Mammal, amphibian and bird distribution
      data were obtained from the International Union for Conservation of
      Nature and Birdlife International (IUCN 2019). Plant range maps came
      from a variety of sources, including the BIEN (Botanical Information and
      Ecology Network) plant database, IUCN and Botanic Garden Conservation
      International (BGCI). A representative subset of the data was obtained
      relative to the taxonomic representativeness in a region (according to
      Kier et al. 2005). This was needed in order to reduce the spatial bias
      of plant species globally. For carbon we used the combined amount of
      above-ground and below-ground biomass carbon density and vulnerable soil
      organic carbon density.

    - **World Terrestrial Ecosystems** (v1, 2015): The new map of terrestrial
      World Ecosystems was derived from the objective development and
      integration of 1) global temperature domains, 2) global moisture
      domains, 3) global landforms, and 4) 2015 global vegetation and land
      use. A total of 431 World Ecosystems were identified, and of these a
      total of 278 units were natural or semi-natural vegetation/environment
      combinations, including different kinds of forestlands, shrublands,
      grasslands, bare areas, and ice/snow regions.

.. _UN Biodiversity Lab: https://unbiodiversitylab.org
.. _STAC catalog: https://stac.unbiodiversitylab.org
.. _WePlan-Forests:
   https://stac.unbiodiversitylab.org/collections/iceed-weplan-forests
.. _Areas of Global Significance for Restoration:
   https://stac.unbiodiversitylab.org/collections/naturemap-areas-global-significance-for-restoration
.. _World Terrestrial Ecosystems:
   https://stac.unbiodiversitylab.org/collections/usgs-world-terrestrial-ecosystems
.. _CC BY-NC-SA 4.0: https://creativecommons.org/licenses/by-nc-sa/4.0/
