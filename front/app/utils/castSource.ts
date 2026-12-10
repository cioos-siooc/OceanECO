/** Who made a ship cast, and a link to its record at the source (`ship_casts.dataset`). */
export function castSource(c: { id: string, dataset: string }): { label: string, link: string, url: string } {
  if (c.dataset === 'ONC_Casts') {
    // id: onc/<ONC location code>/<cast start>
    const location = c.id.split('/')[1] ?? ''
    return { label: 'ONC Community Fishers', link: 'ONC Data Search', url: `https://data.oceannetworks.ca/DataSearch?location=${encodeURIComponent(location)}` }
  }
  // id: <kind>/<IOS profile>
  const profile = c.id.slice(c.id.indexOf('/') + 1)
  return {
    label: 'DFO IOS',
    link: 'CIOOS ERDDAP record',
    url: `https://data.cioospacific.ca/erddap/tabledap/${c.dataset}.htmlTable?&profile=${encodeURIComponent(`"${profile}"`)}`,
  }
}
