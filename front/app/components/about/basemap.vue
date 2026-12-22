<template>
    <!-- BASEMAP LAND, RIVERS AND LAKES (built by scripts/basemap_land.py) -->
    <div class="source-card bg-elevated rounded-lg rounded-xl m-2 p-6">
        <div class="px-4 pt-4 pb-2 text-lg text-[22px] mt-4 mb-2">Map coastline, rivers and lakes</div>
        <p>The map's land outline is cut from three open datasets:</p>
        <ul class="list-disc pl-6 mt-2">
            <li>Land and river mouths: © <a
href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap contributors</a>,
                Open Database License.</li>
            <li>British Columbia rivers and lakes: <a
href="https://www2.gov.bc.ca/gov/content/data/geographic-data-services/topographic-data/freshwater" target="_blank" rel="noopener noreferrer">Freshwater Atlas</a>.
                Contains information licensed under the <a
href="https://www2.gov.bc.ca/gov/content/data/policy-standards/open-data/open-government-licence-bc" target="_blank" rel="noopener noreferrer">Open Government Licence – British Columbia</a>.</li>
            <li>Washington rivers and lakes: U.S. Geological Survey, <a
href="https://www.usgs.gov/national-hydrography" target="_blank" rel="noopener noreferrer">National Hydrography Dataset</a>.</li>
        </ul>
    </div>
</template>
<style scoped>
.source-card a {
    color: var(--ui-primary);
    text-decoration: underline;
    text-decoration-color: color-mix(in oklab, currentColor 40%, transparent);
    text-underline-offset: 3px;
}

.source-card a:hover {
    text-decoration-color: currentColor;
}
</style>
