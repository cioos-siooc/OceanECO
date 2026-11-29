import { chart } from '@/config/palette';

// Observation marker sprites, shared by the map layers, the toolbar's Layers
// buttons and the map key so all three always match. Shape says what the
// instrument is; fill says whether it is reporting now (green) or holds past
// data only (sensor blue, as in every chart).
export const MARKER_LIVE = '#5cc28a';
export const MARKER_INK = '#d4d9de';

export type MarkerShape = 'square' | 'diamond' | 'triangle' | 'capsule';

const SHAPES: Record<MarkerShape, string> = {
    square: '<rect x="8" y="8" width="16" height="16"/>',
    diamond: '<rect x="8" y="8" width="16" height="16" transform="rotate(45 16 16)"/>',
    triangle: '<polygon points="16,5 27,25 5,25"/>',
    capsule: '<rect x="9.5" y="4" width="13" height="24" rx="6.5"/>',
};

/** 32x32 marker SVG: white keyline inside a dark halo, so one of the two contrasts with any background. */
export function markerSvg(shape: MarkerShape, live: boolean): string {
    const s = SHAPES[shape];
    const halo = s.replace('/>', ' fill="none" stroke="rgba(0,0,0,0.7)" stroke-width="6" stroke-linejoin="round"/>');
    const body = s.replace('/>', ` fill="${live ? MARKER_LIVE : chart.sensor}" stroke="${MARKER_INK}" stroke-width="2" stroke-linejoin="round"/>`);
    return `<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">${halo}${body}</svg>`;
}

/** Ship-cast dot: CTD filled, bottle a ring, as the cast layer draws them. */
export function castSvg(kind: 'ctd' | 'bottle'): string {
    const dot = kind === 'bottle'
        ? `<circle cx="16" cy="16" r="6" fill="none" stroke="${chart.sensor}" stroke-width="3"/>`
        : `<circle cx="16" cy="16" r="7" fill="${chart.sensor}" stroke="rgba(0,0,0,0.7)" stroke-width="1.5"/>`;
    return `<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">${dot}</svg>`;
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
