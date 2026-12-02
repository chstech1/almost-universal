# Almost Universal menu icons

The [canonical JSON catalog](../menu-icons.json) contains 52 stable kebab-case IDs in picker order. The adjacent files are standalone 24 × 24 SVGs. The same IDs are suitable for editor selections and a later raster asset lookup.

The catalog has `version`, `viewBox`, `strokeWidth`, source provenance, and an `icons` array. For example, its `plus` record contains:

```json
{
  "id": "plus",
  "label": "Plus",
  "category": "Navigation",
  "file": "menu-icons/plus.svg",
  "upstream": "icons/plus.svg",
  "modified": false,
  "paths": ["M5 12h14", "M12 5v14"]
}
```

Build a local lookup keyed by `id` from the bundled JSON. Render one SVG `path` per string in `paths`. Apply `viewBox="0 0 24 24"`, `fill="none"`, `stroke="currentColor"`, `stroke-width="2"`, and round line caps and joins. Build the SVG through browser DOM APIs. Drafts select a known ID and carry no SVG markup or URL. Treat an empty selection as no icon. A stale or unknown ID can render the label alone. Packaged assets require no network fetch from Lucide. For later DSP rasterization, use the standalone SVG or the same path data at the target size and quantize with the verified asset path.

Source is Lucide 0.562.0 at commit `6b4075b89b4016c4e1fb7165bc340c734ee466ec`. The catalog pins the downloaded source archive digest and records each original source file. The 51 unmodified SVGs are byte-for-byte upstream. **Curtains** redraws Lucide's `theater` symbol as residential curtains, retaining the family stroke settings. The catalog normalizes primitive shapes to equivalent SVG path geometry for the editor. [Pinned upstream source tree](https://github.com/lucide-icons/lucide/tree/6b4075b89b4016c4e1fb7165bc340c734ee466ec/icons)

Keep the full [pinned LICENSE](LICENSE) in every shipped subset or bundle. It preserves the Lucide ISC terms, Lucide contributor copyright, and MIT terms and attribution for Feather-derived portions. [Upstream license at the pinned commit](https://github.com/lucide-icons/lucide/blob/6b4075b89b4016c4e1fb7165bc340c734ee466ec/LICENSE)
