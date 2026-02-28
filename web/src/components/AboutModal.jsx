// "How the model works" — the honest-limitations panel. This is deliberately
// prominent: the data is coarser than a map implies, and the UI has to say so.

export default function AboutModal({ onClose }) {
  return (
    <>
      <div className="about-backdrop" onClick={onClose} />
      <div className="about">
        <button className="btn close" onClick={onClose}>
          ✕ close
        </button>
        <h2>How the model works</h2>
        <p>
          Every hex gets a danger score in [0,1] from four factors — reported violent crime,
          pedestrian collisions, street lighting, and "eyes on the street" — and routes are found
          by charging each street segment its length times <code>(1 + α · danger)</code>. The
          slider is α: at 0 you get the plain shortest path; higher values pay distance for lower
          exposure.
        </p>

        <h3>The data is coarser than it looks — on purpose</h3>
        <p>
          The VPD open data <b>fully redacts</b> violent-crime locations: every record carries
          zeroed coordinates, no street, no time. Violent crime therefore exists only at{" "}
          <b>neighbourhood resolution</b> (24 areas), and this map paints it flat within each area
          rather than faking block-level precision. It's also normalized to a{" "}
          <b>rate per 1,000 residents</b> (2016 census) — raw counts would paint downtown red
          simply for being busy. Stanley Park and Musqueam have no census population, so they're
          shown as grey "no data", never "safe".
        </p>

        <h3>Time of day is real</h3>
        <p>
          Darkness and emptiness penalties switch on at Vancouver's actual sunrise and sunset for
          today's date. "Eyes on the street" at each hour is the stronger of two signals: venues
          open late (OSM) and <b>transit service frequency at that hour</b> (TransLink GTFS) — a
          street with a frequent night bus isn't empty at 2am even if every shop is closed.
        </p>

        <h3>Does it actually predict anything?</h3>
        <p>
          The one testable layer is collisions (real coordinates and dates). Training the surface
          on 2003–2020 and testing on 2021–2025 it never saw:
        </p>
        <table>
          <tbody>
            <tr>
              <th>ROC AUC</th>
              <td>
                <b>0.886</b> (0.5 = chance)
              </td>
            </tr>
            <tr>
              <th>Top 10% of hexes</th>
              <td>
                capture <b>49%</b> of future collisions
              </td>
            </tr>
            <tr>
              <th>Top 20% of hexes</th>
              <td>
                capture <b>68%</b>
              </td>
            </tr>
          </tbody>
        </table>
        <p>
          The crime layer cannot be validated the same way — its locations are redacted — so treat
          it as a reported-incident-rate map, not a prediction.
        </p>

        <h3>Limitations</h3>
        <p>
          Reported incidents ≠ risk; reporting rates vary by area and offence type. The
          violent-crime aggregate includes domestic incidents, which say little about risk to a
          passer-by. The census denominator misses commuters and visitors. Factor weights are
          documented judgment calls (see the ⚙ Weights panel), not fitted values. This is a
          personal project — not a safety product.
        </p>
      </div>
    </>
  );
}
