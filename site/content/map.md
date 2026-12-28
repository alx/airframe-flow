---
date: 2026-12-09
title: "Industrial aircraft map"
description: "Explore aircraft movements and facility roles at Toulouse, Mobile and Mirabel."
dashboard: map
---

### Reading the ground tracks

The map opens on the most recent of the last seven archive days with a ground
track reaching 100 metres from its starting point. If none qualifies, it shows
the latest available day. Use **←** and **→** beside the date to step
through archive days, including days with only short tracks that look like dots
at airport scale.

Copy the address bar link to share the selected day, view, filters, facility
labels, map position and aircraft. Replay opens paused at the shared fix.

Each colour identifies one airframe for the selected day. Nearby parallel tracks
share schematic lanes that adjust as you zoom. Rings mark the last displayed
position per aircraft. Select an aircraft to see the original fixes and each
segment end.

Select a date and an aircraft, or tap a track. **Play fixes** advances one displayed
position at a time. The clock shows archive time in UTC. Playback skips gaps and
does not represent actual speed. The red marker shows the selected position.

The ground layer uses ADS-B surface reports within 5 km of {{< param "airportName" >}}.
A segment needs at least two fixes. The exporter separates flights, airborne
intervals, conflicting timestamps, large jumps and gaps over 60 seconds. It drops
stale fixes when that flag is available and thins closely spaced observations.
A track can represent taxiing, towing or a stationary aircraft. Blank areas can
reflect missing reception.

**Flight overview** retains simplified daily trajectories and 5 km and 30 km
rings. Colours match the ground view. Filter by category or tap a line for flight details.

### Facility references

Numbered pins locate approximate campuses or apron areas. Select a facility for
its role and location source. Multiple hangars can share a campus marker.
Proximity alone cannot establish an assembly milestone, engine test or delivery.

- **Toulouse** · [French SIA ground chart](https://www.sia.aviation-civile.gouv.fr/media/dvd/eAIP_26_NOV_2026/FRANCE/AIRAC-2026-11-26/html/eAIP/Cartes/LFBO/AD_2_LFBO_GMC_01.pdf)
- **Mobile Downtown at Brookley** · [Airbus assembly site](https://www.airbus.com/en/newsroom/press-releases/2020-10-airbus-delivers-its-first-us-assembled-a220-from-mobile-alabama)
- **Mirabel** · [Airbus Canada and Airbus Atlantic campus map](https://aeroemploi.ca/evenements/comment-se-rendre-a-la-journee-portes-ouvertes-d-airbus-atlantique-canada)

For historical research only. Unsuitable for navigation or operational use.
