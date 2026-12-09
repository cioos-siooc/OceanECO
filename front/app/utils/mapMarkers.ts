import { chart } from '@/config/palette';

// Observation marker sprites, shared by the map layers, the toolbar's Layers
// buttons and the map key so all three always match. Shape says what the
// instrument is; filled means reporting now, hollow means past data only. All
// sensor blue, as in every chart; fill, not hue, so colour-blind users see it.
export const MARKER_INK = '#d4d9de';

export type MarkerShape = 'square' | 'diamond' | 'triangle' | 'capsule';

const SHAPES: Record<MarkerShape, string> = {
    square: '<rect x="8" y="8" width="16" height="16"/>',
    diamond: '<rect x="8" y="8" width="16" height="16" transform="rotate(45 16 16)"/>',
    triangle: '<polygon points="16,5 27,25 5,25"/>',
    capsule: '<rect x="9.5" y="4" width="13" height="24" rx="6.5"/>',
};

/**
 * 32x32 marker SVG inside a dark halo: live filled with a white keyline;
 * historic hollow, a blue line on a white keyline so it stays findable over the model field.
 */
export function markerSvg(shape: MarkerShape, live: boolean): string {
    const s = SHAPES[shape];
    const stroke = (color: string, width: number, fill = 'none') =>
        s.replace('/>', ` fill="${fill}" stroke="${color}" stroke-width="${width}" stroke-linejoin="round"/>`);
    const body = live
        ? stroke('rgba(0,0,0,0.7)', 6) + stroke(MARKER_INK, 2, chart.sensor)
        : stroke('rgba(0,0,0,0.7)', 8) + stroke(MARKER_INK, 5) + stroke(chart.sensor, 2.5);
    return `<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">${body}</svg>`;
}

/** Ship-cast dot: CTD filled, bottle a ring, as the cast layer draws them. */
export function castSvg(kind: 'ctd' | 'bottle'): string {
    const dot = kind === 'bottle'
        ? `<circle cx="16" cy="16" r="6" fill="none" stroke="${chart.sensor}" stroke-width="3"/>`
        : `<circle cx="16" cy="16" r="7" fill="${chart.sensor}" stroke="rgba(0,0,0,0.7)" stroke-width="1.5"/>`;
    return `<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">${dot}</svg>`;
}

// Protected-area outlines: warm off-white, apart from sensor blue and the
// rasters' hues.
export const PROTECTED_INK = '#e8e3d0';

/** Protected-area swatch: a dashed outline over a faint fill, as the map draws them. */
export function areaSvg(): string {
    return `<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><path d="M6 9 L20 5 L27 14 L24 26 L9 25 Z" fill="${PROTECTED_INK}" fill-opacity="0.18" stroke="${PROTECTED_INK}" stroke-width="2.2" stroke-dasharray="4 2.5" stroke-linejoin="round"/></svg>`;
}

/** Model layer: a sea patch shaded like the map's field (cmocean thermal). */
export function fieldSvg(): string {
    const stops = ['#2c3395', '#8a4d93', '#e0705e', '#fbb43d', '#e8fa5b']
        .map((c, i, a) => `<stop offset="${i / (a.length - 1)}" stop-color="${c}"/>`).join('');
    return `<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><defs><linearGradient id="oe-field" x1="0" y1="1" x2="1" y2="0">${stops}</linearGradient></defs><path d="M6 9 L20 5 L27 14 L24 26 L9 25 Z" fill="url(#oe-field)" stroke="rgba(0,0,0,0.6)" stroke-width="1.2" stroke-linejoin="round"/></svg>`;
}

// Aquaculture sites, apart from the observation colours: shellfish ochre, finfish salmon.
const AQUA = {
    shellfish: {
        ink: '#e3c46b',
        // Scallop: a ribbed fan on its hinge.
        shape: '<path d="M16 25 L6 12.5 A11 11 0 0 1 26 12.5 Z"/>',
        detail: '<path d="M16 25 L10.5 8.5 M16 25 L16 6.5 M16 25 L21.5 8.5" stroke="#13161a" stroke-width="1.2" fill="none"/>',
    },
    finfish: {
        ink: '#f0907a',
        // Fish: body and forked tail, eye in front.
        shape: '<path d="M4.5 16 Q12 8 20 14.5 L27.5 9.5 L25 16 L27.5 22.5 L20 17.5 Q12 24 4.5 16 Z"/>',
        detail: '<circle cx="9.5" cy="15" r="1.4" fill="#13161a"/>',
    },
};

/** Aquaculture site: a shellfish farm is a scallop, a finfish farm (net pens) a fish. */
export function siteSvg(kind: 'shellfish' | 'finfish'): string {
    const { ink, shape, detail } = AQUA[kind];
    const halo = shape.replace('/>', ' fill="none" stroke="rgba(0,0,0,0.7)" stroke-width="4" stroke-linejoin="round"/>');
    const body = shape.replace('/>', ` fill="${ink}" stroke="#13161a" stroke-width="1.3" stroke-linejoin="round"/>`);
    return `<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">${halo}${body}${detail}</svg>`;
}

/** Rasterise an SVG and add it as a map image at pixelRatio 2, so it stays crisp. */
export async function addSvgImage(map: any, id: string, svg: string, size: number): Promise<void> {
    if (map.hasImage(id)) map.removeImage(id);
    const img = new Image(size, size);
    img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
    try { await img.decode(); } catch { return; }
    const canvas = document.createElement('canvas');
    canvas.width = size;
    canvas.height = size;
    canvas.getContext('2d')!.drawImage(img, 0, 0);
    map.addImage(id, canvas.getContext('2d')!.getImageData(0, 0, size, size), { pixelRatio: 2 });
}
