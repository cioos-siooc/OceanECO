<template>
  <!-- Find a reference site (farm or protected area) by name, species or
       designation. Opened from the toolbar's Context row (MapOverlays.vue). -->
  <div class="site">
    <UInput
      v-model="query" icon="i-mdi-magnify" placeholder="Farm, species or protected area" size="sm" autofocus
      @keydown.enter="matches[0] && go(matches[0])" />
    <p v-if="failed" class="text-xs text-muted">Couldn't load the sites.</p>
    <ul v-else-if="matches.length" class="site__list">
      <li v-for="s in matches" :key="s.id">
        <button type="button" class="site__row" @click="go(s)">
          <!-- eslint-disable-next-line vue/no-v-html -- our own SVG from utils/mapMarkers -->
          <span class="site__swatch" v-html="SWATCH[s.kind]" />
          <span class="min-w-0">
            <span class="site__name">{{ s.name }}<span v-if="s.kind !== 'protected'" class="site__coord oe-tnum"> · {{ fmtCoord(s.bbox[1], s.bbox[0]) }}</span></span>
            <span class="site__sub">{{ s.sub }}</span>
          </span>
        </button>
      </li>
    </ul>
    <p v-else-if="query.trim() && sites.length" class="text-xs text-muted">No site matches "{{ query }}"</p>
    <p v-if="more" class="text-xs text-muted">{{ more }} more: refine the search</p>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import { useMainStore } from "../stores/main";
import { fmtCoord } from "../utils/format";
import { areaSvg, siteSvg } from "../utils/mapMarkers";

const emit = defineEmits<{ (e: "done"): void }>();
const mainStore = useMainStore();

type Kind = "protected" | "shellfish" | "finfish";
type Site = { id: number; kind: Kind; name: string; sub: string; text: string; bbox: [number, number, number, number] };

const SWATCH: Record<Kind, string> = { protected: areaSvg(), shellfish: siteSvg("shellfish"), finfish: siteSvg("finfish") };
const LIMIT = 50;

// The same static files the map layers draw (scripts/fetch_map_layers.py), loaded once per page.
let loading: Promise<Site[]> | null = null;
function loadSites(): Promise<Site[]> {
  loading ??= Promise.all(["aquaculture", "protected_areas"].map(f => $fetch<any>(`/layers/${f}.geojson`)))
    .then(([aq, pa]) => [...aq.features, ...pa.features].map((f: any, id: number): Site => {
      const p = f.properties;
      const kind: Kind = p.kind ?? "protected";
      const sub = kind === "protected"
        ? [p.designation, p.manager].filter(Boolean).join(" · ")
        : [kind === "finfish" ? "Finfish farm" : "Shellfish farm", p.species].filter(Boolean).join(" · ");
      return { id, kind, name: p.name, sub, text: `${p.name} ${sub}`.toLowerCase(), bbox: bbox(f.geometry.coordinates) };
    }))
    .catch((e) => { loading = null; throw e; });
  return loading;
}

function bbox(coords: any): [number, number, number, number] {
  const b: [number, number, number, number] = [Infinity, Infinity, -Infinity, -Infinity];
  (function walk(c: any) {
    if (typeof c[0] === "number") {
      b[0] = Math.min(b[0], c[0]); b[1] = Math.min(b[1], c[1]);
      b[2] = Math.max(b[2], c[0]); b[3] = Math.max(b[3], c[1]);
    } else c.forEach(walk);
  })(coords);
  return b;
}

const sites = ref<Site[]>([]);
const failed = ref(false);
const query = ref("");
onMounted(() => loadSites().then(s => { sites.value = s; }).catch(() => { failed.value = true; }));

// Every word must match; name matches rank above species/designation-only ones.
const found = computed(() => {
  const words = query.value.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const hits = sites.value.filter(s => words.every(w => s.text.includes(w)));
  const inName = (s: Site) => words.every(w => s.name.toLowerCase().includes(w));
  return [...hits.filter(inName), ...hits.filter(s => !inName(s))];
});
const matches = computed(() => found.value.slice(0, LIMIT));
const more = computed(() => Math.max(0, found.value.length - LIMIT));

/** Turn the site's layer on and bring it into view; a farm becomes the clicked point, as a map click on it would. */
function go(s: Site) {
  if (s.kind === "protected") mainStore.setShowProtectedAreas(true);
  else if (s.kind === "shellfish") mainStore.setShowShellfish(true);
  else mainStore.setShowFinfish(true);
  // An area's middle may be land, so only a farm sets the point.
  if (s.kind !== "protected") {
    mainStore.setSelectedSensor(null);
    mainStore.selectGlider(null);
    mainStore.selectCast(null);
    mainStore.setLastClickedMapPoint({ lat: s.bbox[1], lng: s.bbox[0] });
  }
  mainStore.setMapFocus(s.bbox);
  emit("done");
}
</script>

<style scoped>
.site {
  display: grid;
  gap: 8px;
  padding: 10px;
  width: 320px;
}

.site__list {
  display: grid;
  max-height: 320px;
  overflow-y: auto;
}

.site__row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 4px 6px;
  text-align: left;
  cursor: pointer;
}

.site__row:hover,
.site__row:focus-visible {
  background: var(--ui-bg-elevated);
  outline: none;
}

.site__swatch {
  flex: none;
  display: grid;
}

.site__swatch :deep(svg) {
  width: 18px;
  height: 18px;
}

.site__name,
.site__sub {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.site__name {
  font-size: 12px;
}

.site__sub,
.site__coord {
  font-size: 11px;
  color: var(--ui-text-muted);
}
</style>
