/**
 * How to cite each model, written into the preamble of every CSV holding its
 * values. Same references as the About page's source cards (components/about/).
 */
export const MODEL_CITATIONS: Record<string, string[]> = {
    SalishSeaCast: [
        'Jarníková T., Ianson D., Allen S.E., Shao A.E., Olson E.M. (2022). Anthropogenic Carbon Increase has Caused Critical Shifts in Aragonite Saturation Across a Sensitive Coastal System. Global Biogeochemical Cycles, 36(7). https://doi.org/10.1029/2021GB007024',
        'Moore-Maley, B. L., S. E. Allen, and D. Ianson (2016). Locally-driven interannual variability of near-surface pH and ΩA in the Strait of Georgia. J. Geophys. Res. Oceans, 121(3), 1600–1625. https://dx.doi.org/10.1002/2015JC01111',
        'More: https://github.com/SalishSeaCast/docs/blob/main/CITATION.rst',
    ],
    LiveOcean: [
        'MacCready, P., Xiong, J., Carini, R., & Newton, J. (2025). LiveOcean. Benefits of Ocean Observing Catalog (BOOC), 3(1). https://doi.org/10.15351/3068-2320.1117',
        'MacCready, P., McCabe, R. M., Siedlecki, S. A., Lorenz, M., Giddings, S. N., Bos, J., Albertson, S., Banas, N. S., & Garnier, S. (2021). Estuarine Circulation, Mixing, and Residence Times in the Salish Sea. Journal of Geophysical Research: Oceans, 126(2). https://doi.org/10.1029/2020jc016738',
    ],
}

/** Citation lines for a model source ([] for one with none on file). */
export const modelCitations = (source: string | null | undefined): string[] => MODEL_CITATIONS[source ?? ''] ?? []
