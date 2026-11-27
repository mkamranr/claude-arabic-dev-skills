---
name: rtl-i18n-audit
description: Audit and fix a web or mobile-web codebase for right-to-left (Arabic, Hebrew, Persian, Urdu) support — converts physical CSS (margin-left, left, text-align left, float), React style keys and Tailwind classes (ml-, pr-, text-left, rounded-l) to logical equivalents, and flags missing dir/lang, unmirrored directional icons, locale-less date/number formatting, Arabic plural handling and string-concatenated UI text. Use when adding Arabic or any RTL language to an app, when a layout "breaks" or looks mirrored wrong in Arabic, when reviewing a PR for i18n/RTL readiness, or when the user asks for logical CSS properties.
license: Apache-2.0
compatibility: Python 3.8+, standard library only. Tailwind fixes assume Tailwind CSS 3.3+ (logical utilities ms-/me-/ps-/pe-/start-/end-).
metadata:
  version: "1.0.0"
---

# RTL / i18n readiness audit

Adding `dir="rtl"` is 10% of RTL support. The rest is every `margin-left`, `pl-4`,
`left: 0`, arrow icon and `"Hello " + name` in the codebase. This skill finds them
mechanically, fixes the safe ones, and gives a review list for the rest.

## Workflow

1. **Scan** (read-only):
   ```bash
   python scripts/rtl_audit.py src/ [more paths] > rtl-report.md      # or --format json
   ```
   Default excludes: node_modules, dist, build, .next, vendor, coverage …
2. **Check Tailwind version** before fixing Tailwind classes: `grep tailwindcss package.json`.
   Below 3.3, run with `--no-tailwind` and suggest the upgrade or the `rtl:` variant.
3. **Preview, then apply** the mechanical fixes on a clean git tree:
   ```bash
   python scripts/rtl_audit.py src/ --fix --dry-run | less    # unified diff
   python scripts/rtl_audit.py src/ --fix --no-backup         # in git: no .rtlbak needed
   ```
   Logical properties render identically in LTR, so these fixes are safe for the existing
   UI. `float: inline-start/end` needs Chrome 118+/Safari 15+/Firefox 55+ — if the project
   supports older browsers keep `float` and add `[dir="rtl"]` overrides instead.
4. **Work through "Needs human review"** using the guidance below. Fix, don't just report.
5. **Wire up direction at the root** (if missing):
   - HTML: `<html lang={locale} dir={rtlLocales.has(lang) ? "rtl" : "ltr"}>`
     (RTL languages: ar, he, fa, ur, ps, sd, ug, yi, dv, ckb).
   - Next.js app router: set `lang`/`dir` on `<html>` in `app/[locale]/layout.tsx`.
   - React Native: `I18nManager.forceRTL(true)` + reload; use `start`/`end` style keys.
   - Component libraries: MUI `createTheme({ direction: "rtl" })` + `stylis-plugin-rtl`;
     Ant Design `<ConfigProvider direction="rtl">`; Chakra `direction: "rtl"` in theme;
     Bootstrap 5 ships `bootstrap.rtl.css`.
6. **Verify visually**: load key pages with `dir="rtl"` and `lang="ar"` (Playwright
   screenshot both directions) and check nav, forms, tables, modals, toasts, carousels,
   progress/steppers and charts.

## Review-item guidance

- **4-value shorthands** `margin: 0 4px 0 8px` → `margin-block: 0; margin-inline: 8px 4px;`
  (inline order is *start end*).
- **Icons**: mirror arrows/chevrons/back/forward/undo/redo/"send"/list-indent icons
  (`[dir="rtl"] .icon-dir { transform: scaleX(-1) }` or Tailwind `rtl:-scale-x-100`).
  Do **not** mirror: media play/pause, clocks, checkmarks, logos, slashes, charts' time axis
  semantics, phone/keyboard icons.
- **translateX / animations / drawers**: slide-in from `inline-start`; multiply offsets by
  `dir === "rtl" ? -1 : 1` or use `rtl:` variants.
- **`direction: ltr`** is correct only for code, phone numbers, emails, IBANs, URLs, OTP inputs.
- **Text in SVG/canvas**: SVG `<text>` needs `direction="rtl"` (then `text-anchor="start"`
  anchors at the right edge); canvas needs `ctx.direction = "rtl"`.
- **Concatenated strings** `"Hello " + name + " welcome back"` → ICU message
  `"Hello {name}, welcome back"` (react-intl, i18next-icu, FormatJS, Angular i18n).
- **Plurals**: Arabic has six plural categories (`zero, one, two, few, many, other`).
  Never `count === 1 ? "item" : "items"`; use `Intl.PluralRules` / ICU `{count, plural, …}`
  and make sure translators fill all six.
- **Numbers/dates**: always pass the locale. Defaults differ by region — in current ICU
  `ar-AE` formats `1,234.5` with Western digits while `ar-SA`/`ar-EG` give `١٬٢٣٤٫٥`.
  Pin explicitly when it matters: `ar-AE-u-nu-latn` or `ar-u-nu-arab`; Hijri calendar via
  `ar-SA-u-ca-islamic-umalqura`.
- **Inputs**: phone/email/URL/number inputs get `dir="ltr"`; free-text inputs
  `dir="auto"` so mixed user content aligns by its first strong character.
- **User-generated content** displayed in lists: wrap in `<bdi>` so names in another
  script don't scramble neighbouring punctuation.
- **Fonts**: give Arabic its own font in the stack (e.g. `"IBM Plex Sans Arabic", "Noto Sans Arabic", system-ui`)
  and increase line-height; never apply `letter-spacing` to Arabic text.
- **Sorting/search**: `localeCompare(b, "ar")`, and normalize Arabic search input
  (see `arabic-text-normalize`).

## What the script does *not* catch

Logic that computes positions in JS (`el.style.left = x`), `scrollLeft` (negative or
reversed in RTL depending on browser history), third-party widgets, CSS-in-JS object
syntax outside `style={{}}`, and class names built dynamically (`` `ml-${n}` ``). Grep for
`scrollLeft`, `.left =`, `offsetLeft`, `getBoundingClientRect().left` and review them by hand.
