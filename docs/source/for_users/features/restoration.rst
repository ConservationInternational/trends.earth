.. _ecosystem_restoration_monitoring:

Ecosystem Restoration Monitoring
================================

The **Ecosystems Restoration Monitoring** tools in |trends.earth| support
creating, monitoring, and reporting on the core spatial indicators of the GEF-8
Ecosystem Restoration Integrated Program (ERIP). These indicators track
terrestrial protected areas under improved management, land and ecosystems
under restoration, and landscapes under improved management practices.

ERIP indicators
---------------

|trends.earth| reports on three of the GEF-8 core indicators. Each indicator
is divided into sub-indicators, and progress is reported for each
sub-indicator, as an area in hectares, against its target.

1. Under improved management
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Terrestrial protected areas created or under improved management for
conservation and sustainable use.

+------------------------------------------+------------------------------------------------------------+
| Sub-indicator                            | Description                                                |
+==========================================+============================================================+
| 1.1 Protected areas newly created        | Terrestrial protected areas newly created.                 |
+------------------------------------------+------------------------------------------------------------+
| 1.2 Improved management effectiveness    | Terrestrial protected areas under improved management      |
|                                          | effectiveness.                                             |
+------------------------------------------+------------------------------------------------------------+

3. Under restoration
~~~~~~~~~~~~~~~~~~~~

Area of land and ecosystems under restoration.

+------------------------------------------+------------------------------------------------------------+
| Sub-indicator                            | Description                                                |
+==========================================+============================================================+
| 3.1 Degraded agricultural lands          | Area of degraded agricultural lands under restoration.     |
+------------------------------------------+------------------------------------------------------------+
| 3.2 Forest and forest land               | Area of forest and forest land under restoration.          |
+------------------------------------------+------------------------------------------------------------+
| 3.3 Natural grasslands and woodlands     | Area of natural grasslands and woodlands under             |
|                                          | restoration.                                               |
+------------------------------------------+------------------------------------------------------------+
| 3.4 Wetlands, estuaries and mangroves    | Area of wetlands (including estuaries and mangroves) under |
|                                          | restoration.                                               |
+------------------------------------------+------------------------------------------------------------+

4. Under improved practices
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Area of landscapes under improved practices, excluding protected areas.

+------------------------------------------+------------------------------------------------------------+
| Sub-indicator                            | Description                                                |
+==========================================+============================================================+
| 4.1 Management benefiting biodiversity   | Area of landscapes under improved management to benefit    |
|                                          | biodiversity.                                              |
+------------------------------------------+------------------------------------------------------------+
| 4.2 Third-party certification            | Area of landscapes that meet national or international     |
|                                          | third-party certification that incorporates biodiversity   |
|                                          | considerations.                                            |
+------------------------------------------+------------------------------------------------------------+
| 4.3 Sustainable production systems       | Area of landscapes under sustainable land management in    |
|                                          | production systems.                                        |
+------------------------------------------+------------------------------------------------------------+
| 4.4 HCV forest loss avoided              | Area of High Conservation Value (HCV) forest loss avoided. |
+------------------------------------------+------------------------------------------------------------+

.. important::
    The indicator and sub-indicator labels in the report data and in the
    spatial data (the ``Indicator`` and ``Sub_Indic`` fields) must be written
    exactly as listed above, for example ``3. Under restoration`` and
    ``3.2 Forest and forest land``. A sub-indicator must also be under its own
    indicator, otherwise the data is rejected.

Input data
----------

The **Reporting Restoration Progress** tool uses two inputs: the report data
(1) and the spatial input of the restoration sites (2). Both inputs have a
**Download template here** link to create a template to fill in.

.. figure:: /static/documentation/restoration_monitoring/input_data.png
   :align: center

   The inputs of the **Reporting Restoration Progress** tool: the report data (1) and the spatial input of the restoration sites (2).

Report data (XLSX)
~~~~~~~~~~~~~~~~~~

The report data is an Excel file (``.xlsx``) with the target and the reported
progress of each sub-indicator. The first sheet has a header row with the
columns below, and one row per sub-indicator of a child project.

+-----------------------+---------------------------------------------------------+
| Column                | Description                                             |
+=======================+=========================================================+
| ``GEF_CP_ID``         | GEF identification of the child project.                |
+-----------------------+---------------------------------------------------------+
| ``Country``           | ISO3 code of the country of the child project, e.g.     |
|                       | ``IND``.                                                |
+-----------------------+---------------------------------------------------------+
| ``indicator``         | Full name of the indicator, e.g.                        |
|                       | ``1. Under improved management``.                       |
+-----------------------+---------------------------------------------------------+
| ``sub_indicator``     | Full name of the sub-indicator, e.g.                    |
|                       | ``1.1 Protected areas newly created``.                  |
+-----------------------+---------------------------------------------------------+
| ``target``            | Reporting target, in hectares.                          |
+-----------------------+---------------------------------------------------------+
| ``reported_progress`` | Reported progress, in hectares.                         |
+-----------------------+---------------------------------------------------------+

The indicator totals are the sums of their sub-indicators.

To create the template, click **Download template here** below the report data
field and select the country. The template has one row for each sub-indicator
of each child project of the country, with ``GEF_CP_ID``, ``Country``,
``indicator`` and ``sub_indicator`` already filled in. When the country has no
known child project, the template uses the example child project ``99999``,
which must be replaced by the GEF identification of the child project. Fill in
the ``target`` and ``reported_progress`` columns.

.. figure:: /static/documentation/restoration_monitoring/input_data_excel.png
   :align: center

   Report data template, with one row for each sub-indicator of a child project.

Spatial input (restoration sites)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The spatial input is the boundaries of the restoration sites. A spatial
boundary refers to the boundary of a restoration site using a closed polygon.
This boundary should accurately reflect the restoration site, excluding any
surrounding areas that are not part of the project implementation, private
property or protected area.

To create the template, click **Download template here** below the spatial
input field, and set:

- **Country**: ISO3 code of the country of the sites.
- **Date**: date of the version of the restoration sites, used in the name of
  the files.
- **Format**: Shapefile, GeoJSON, KML or KMZ.
- **Attributes in a separate XLSX**: save the attributes of the sites in an
  XLSX file instead of in the spatial layer.

.. figure:: /static/documentation/restoration_monitoring/input_data_spatial_template_config.png
   :align: center

   Settings of the restoration sites template.

The template is named ``[ISO3]_V[YYYYMMDD]``, from the country and the date,
e.g. ``XXX_V20261215``. Every spatial input layer must be named this way, and
all the layers of a report must be of the same country.

The attributes of the sites are in the spatial layer, or can be separated in
an XLSX of the same name in the same folder, e.g. ``IND_V20261231.kml`` and
``IND_V20261231.xlsx``. The XLSX has the ERIP defined attributes as columns,
one row per site, and the Name of each polygon is its ``Site_ID``.

The template has a form to fill in the attributes of each site in QGIS:

.. figure:: /static/documentation/restoration_monitoring/input_data_spatial_attributes.png
   :align: center

   Attributes of the restoration sites template in QGIS.

+---------------+----------+------------------------------------------------------+
| Attribute     | Required | Description                                          |
+===============+==========+======================================================+
| ``GEF_CP_ID`` | Yes      | GEF identification of the child project, five        |
|               |          | numbers, e.g. ``11130``.                             |
+---------------+----------+------------------------------------------------------+
| ``Country``   | Yes      | ISO3 code of the country, the same as the country in |
|               |          | the layer name.                                      |
+---------------+----------+------------------------------------------------------+
| ``Site_ID``   | Yes      | Unique identification of the site,                   |
|               |          | ``[ISO3]_[SiteNumber]``, e.g. ``HTI_0023``. It       |
|               |          | starts with the ``Country`` of the site.             |
+---------------+----------+------------------------------------------------------+
| ``Date``      | Yes      | Date of the site, a date or a text ``YYYY_MM_DD``,   |
|               |          | e.g. ``2026_05_26``. It cannot be after the date of  |
|               |          | the layer.                                           |
+---------------+----------+------------------------------------------------------+
| ``Indicator`` | Yes      | Full name of the indicator, e.g.                     |
|               |          | ``3. Under restoration``.                            |
+---------------+----------+------------------------------------------------------+
| ``Sub_Indic`` | Yes      | Full name of the sub-indicator, e.g.                 |
|               |          | ``3.2 Forest and forest land``.                      |
+---------------+----------+------------------------------------------------------+
| ``Area_Type`` | No       | Type of area of the site.                            |
+---------------+----------+------------------------------------------------------+
| ``Activity``  | No       | Restoration activity of the site.                    |
+---------------+----------+------------------------------------------------------+
| ``Source``    | No       | Source of the site data.                             |
+---------------+----------+------------------------------------------------------+

.. note::
    The GeoJSON and KML templates have an example site, with:

    - ``GEF_CP_ID``: ``99999``
    - ``Area_Type``: ``Example site, delete it``

    Delete it before using the layer: the example site is rejected.

The spatial input is validated before the report is generated:

- The file is a GeoJSON, KML, KMZ or Shapefile, in ``EPSG:4326``.
- Every site is a valid closed polygon, and has a value for every required
  attribute.
- ``Site_ID`` is unique in the layer.
- Sites of the same indicator in the same year do not overlap, also when they
  are in different layers or of different sub-indicators. Sites of different
  indicators, or of different years, can overlap, and sites touching only on
  their boundaries do not overlap.

More than one file can be selected as spatial input. Click **Load to QGIS**
to add the selected files to the map, e.g. to check or edit the sites.

Reporting scope
---------------

The **Reporting scope** (1) sets which part of the report data and of the
restoration sites is in the report. Three scopes are available: **Project**,
**Country** and **Custom AOI**. The options below the reporting scope change
with the selected scope.

.. figure:: /static/documentation/restoration_monitoring/reporting_scope_project.png
   :align: center

   The **Project** reporting scope (1), with the **Filter data by projects**
   options (2).

Project
~~~~~~~

The report is of the child projects of the report data. The analysis area of
the report is the project intervention area. Under **Filter data by
projects** (2), select:

- **All child projects**: the report has all the child projects of the report
  data, and all the restoration sites.
- **Child project**: the report has only one child project, its rows of the
  report data and its restoration sites. The list has the ``GEF_CP_ID`` of the
  child projects of the report data, and can be searched by any part of the
  ``GEF_CP_ID``.

.. figure:: /static/documentation/restoration_monitoring/reporting_scope_project_2.png
   :align: center

   A child project selected in **Filter data by projects**.

Country
~~~~~~~

The report is of one country: its rows of the report data, and its restoration
sites. The analysis area of the report is the national boundary. Under
**Select country**, select the ISO3 code of the country. The list has the
countries of the report data, and can be searched by any part of the ISO3
code.

The spatial input must have a layer of the selected country, e.g.
``IND_V20261231`` for ``IND``.

.. figure:: /static/documentation/restoration_monitoring/reporting_scope_country.png
   :align: center

   The **Country** reporting scope, with the country selected in **Select
   country**.

Custom AOI
~~~~~~~~~~

The report is of an area of interest (AOI). Under **Area of Interest**, the
current region is shown: click **Change region** to set the area of interest
in the |trends.earth| settings. The AOI must be a polygon.

The report has only the restoration sites that intersect the AOI, with the
area of their part inside the AOI. Sites that only touch the boundary of the
AOI are not included.

.. figure:: /static/documentation/restoration_monitoring/reporting_scope_aoi.png
   :align: center

   The **Custom AOI** reporting scope, with the current region in **Area of
   Interest**.

.. note::
    The sites listed in :ref:`restoration_advanced_options` follow the
    reporting scope.

.. _restoration_advanced_options:

Advanced options
----------------

The **Advanced options** set the sites drawn in the maps of the report. Click
**Advanced options** to expand it.

.. figure:: /static/documentation/restoration_monitoring/advanced_options.png
   :align: center

   The sites of each indicator in **Advanced options**.

There is one list of sites for each indicator: **1. Under improved
management**, **3. Under restoration** and **4. Under improved practices**.
Each list has the ``Site_ID`` of the sites of the indicator, and all the sites
are selected by default.

- Check or uncheck a site to draw it in the maps of the indicator, or not.
- Click **Select all** or **Unselect all** to check or uncheck all the sites
  of the indicator.

The lists are filled in when the spatial input is selected, and follow the
reporting scope: only the sites of the selected child project, or of the
selected country, are listed. When the spatial input has more than one file,
the sites are listed from the latest file, by the date in its name, e.g.
``IND_V20261231``.

.. note::
    The selected sites only change the maps of the report. The areas of the
    report are always calculated from all the sites in the reporting scope.

An indicator with sites must have one site selected at least, otherwise the
report is not generated.

.. _restoration_output:

Output
------

When the report is generated, it is listed in the **Datasets** tab. Every
report has its own output folder, in the ``datasets`` folder of the
:ref:`base data directory <tut_settings>`, named by the ID of the job. To open
it, open the details of the dataset and click the folder button next to its
path.

The output folder has:

.. code-block:: text

    <job ID>/
    ├── Restoration_Progress_Report.pdf
    ├── restoration_progress_report_data.xlsx
    ├── Report_Manifest.json
    ├── <job name>.json
    ├── custom_aoi.geojson
    ├── charts/
    │   ├── chart-summary.png
    │   └── ...
    ├── spatial_data/
    │   ├── IND_V20261231.geojson
    │   └── ...
    ├── validated_restoration_sites/
    │   ├── 2025.geojson
    │   └── ...
    └── SDG_Outputs/
        └── SDG_Outputs.tif

+-------------------------------------------+------------------------------------------------+
| File or folder                            | Description                                    |
+===========================================+================================================+
| ``Restoration_Progress_Report.pdf``       | The report.                                    |
+-------------------------------------------+------------------------------------------------+
| ``restoration_progress_report_data.xlsx`` | A copy of the report data, as it is, with the  |
|                                           | rows of all the child projects.                |
+-------------------------------------------+------------------------------------------------+
| ``Report_Manifest.json``                  | The record of the report: job, reporting       |
|                                           | scope, inputs, versions, parameters,           |
|                                           | validation, export status and checksums.       |
+-------------------------------------------+------------------------------------------------+
| ``<job name>.json``                       | The inputs of the job.                         |
+-------------------------------------------+------------------------------------------------+
| ``custom_aoi.geojson``                    | The AOI of the report, in EPSG:4326. Only with |
|                                           | the **Custom AOI** reporting scope.            |
+-------------------------------------------+------------------------------------------------+
| ``charts/``                               | The charts of the report, as PNG.              |
+-------------------------------------------+------------------------------------------------+
| ``spatial_data/``                         | A copy of the files of the spatial input, as   |
|                                           | they are, with the sites of all the child      |
|                                           | projects.                                      |
+-------------------------------------------+------------------------------------------------+
| ``validated_restoration_sites/``          | The validated sites used by the report, one    |
|                                           | GeoJSON per year of the reporting period.      |
+-------------------------------------------+------------------------------------------------+
| ``SDG_Outputs/``                          | The SDG 15.3.1, population and land cover      |
|                                           | layers cropped by the sites. Only when these   |
|                                           | layers are selected.                           |
+-------------------------------------------+------------------------------------------------+

Report
~~~~~~

``Restoration_Progress_Report.pdf`` starts with a summary of all the
indicators, followed by the pages of each indicator.

**Summary**

.. figure:: /static/documentation/restoration_monitoring/report_page_1.png
   :align: center

   The first page of the report.

The first page has the title of the report, and a table of the report fields:

- **Reporting scope**: Project, Country or Custom AOI.
- **Country**: the ISO3 code of the country of the spatial input.
- **GEF Child Project**: the selected child project, or **All projects**.
- **Analysis area**: **Project intervention area**, **National boundary** or
  **Custom AOI**, by the reporting scope.
- **Reporting period**: from the baseline year to the monitoring year.
- **Report generated**: the date of the report.
- **Spatial data version**: the names of the spatial input layers, e.g.
  ``IND_V20251231 • IND_V20261231``.

**Progress against reporting targets** has four values for all the
indicators:

- **Reporting target**: the sum of the ``target`` of the report data.
- **Reported progress**: the sum of the ``reported_progress`` of the report
  data.
- **Spatially supported**: the area of the sites with a ``Date`` in the
  monitoring year.
- **Target achieved**: the spatially supported area, as a percent of the
  reporting target.

The chart under them has the same values for each indicator.

.. note::
    The areas of the indicators can overlap, and are different management
    concepts. Do not add them up.

**Indicator pages**

.. figure:: /static/documentation/restoration_monitoring/report_page_2.png
   :align: center

   The page of **Indicator 1**.

The page of each indicator has its description, and the same four values for
the indicator. **Satellite monitoring evidence** has two maps of the sites
selected in :ref:`restoration_advanced_options`:

- **Baseline satellite image**: the sites of the baseline year.
- **Latest satellite image**: the sites of the monitoring year.

The maps show the sites over the EOxCloudless Sentinel-2 imagery of their
year, available from 2018 to 2025. A year without imagery has only the sites,
with **No imagery for <year>** in the note under the maps.

Under the maps there are two charts:

- **Current progress**: the reporting target, reported progress and
  spatially supported area of the indicator.
- **Progress over time**: the spatially supported area of each year of the
  reporting period, with the reporting target as a dashed line.

.. figure:: /static/documentation/restoration_monitoring/report_page_3.png
   :align: center

   The sub-indicator detail of **Indicator 1**.

The next page, **Sub-indicator detail**, has a chart and a table of the
reporting target, reported progress, spatially supported area and progress of
each sub-indicator, with the total of the indicator. The progress is the
spatially supported area as a percent of the reporting target, or ``-`` when
there is no target.

Indicators 3 and 4 follow in the next pages, with the same pages as
Indicator 1.

Validated restoration sites
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Each GeoJSON of ``validated_restoration_sites/`` is named by its year, e.g.
``2025.geojson``, in EPSG:4326. It has only the sites in the reporting scope.
With the **Custom AOI** reporting scope, the geometry of a site is not
clipped, but its ``Area_ha`` is the area of its part inside the AOI. Each site
has:

+-----------------+--------------------------------------------------------+
| Attribute       | Description                                            |
+=================+========================================================+
| ``GEF_CP_ID``   | The GEF child project ID of the site.                  |
+-----------------+--------------------------------------------------------+
| ``Country``     | The ISO3 code of the country of the site.              |
+-----------------+--------------------------------------------------------+
| ``Site_ID``     | The ID of the site.                                    |
+-----------------+--------------------------------------------------------+
| ``Indicator``   | The ERIP indicator of the site.                        |
+-----------------+--------------------------------------------------------+
| ``Sub_Indic``   | The ERIP sub-indicator of the site.                    |
+-----------------+--------------------------------------------------------+
| ``Date``        | The date of the site, as ``YYYY-MM-DD``.               |
+-----------------+--------------------------------------------------------+
| ``Area_ha``     | The area of the site, in hectares, calculated by       |
|                 | |trends.earth|.                                        |
+-----------------+--------------------------------------------------------+
| ``Layer``       | The name of the spatial input layer of the site, e.g.  |
|                 | ``IND_V20261231``.                                     |
+-----------------+--------------------------------------------------------+

Report manifest
~~~~~~~~~~~~~~~

``Report_Manifest.json`` is written also when the report is not generated.
Its ``validation`` has the result of each check, and its ``export`` has the
status of the report, ``success`` or ``failed``, with the error. The error is
also added to the notes of the dataset.

The ``checksums`` have the SHA-256 checksum of every file of the output
folder, to check that the files were not changed after the report was
generated.
