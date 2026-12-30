# Vouchreel brand variants (derived from master-logo.png)

The master artwork is a single flattened PNG (1254×1254, deep-navy background)
with the symbol, wordmark and tagline baked in — it contains no separable
vector elements. These variants are therefore **crops of the actual master
artwork**, not redraws: no pixels of the symbol were altered, stretched or
reconstructed. SVG derivation is not practical from this source; a vector
source would be needed for that.

| File | Contents | Intended use |
| --- | --- | --- |
| `symbol.png` | Layered-screen V/play symbol only (rounded-corner alpha) | App icon, compact/symbol-only contexts |
| `lockup-compact.png` | Symbol + wordmark (tagline excluded) | Constrained spacious headers |
| `lockup-full.png` | Symbol + wordmark + tagline (trimmed master) | Splash/about/full presentations |

In-app, the sidebar uses the symbol-only crop
(`frontend/src/assets/brand-symbol.png`, downscaled copy) beside the
Plus Jakarta Sans wordmark with the tagline set in sentence case beneath it.
The master file `branding/master-logo.png` is unchanged.
