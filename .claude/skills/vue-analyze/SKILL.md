---
name: vue-analyze
description: Analyze the structure of Vue 3 components in client/src and report performance and code-reuse optimizations, plus violations of project conventions (i18n, filters, currency). Analysis only, never edits code. Use when asked to review, audit or optimize a .vue file or folder, or to find duplicated logic to extract into composables.
---

# Vue Component Analysis

Read-only audit of Vue 3 (Composition API) components in this project. Produce a report; **never edit files**.

## Scope

- Target = the path given as argument (a `.vue` file or a folder such as `client/src/views`). If none is given, ask which file or folder to analyze. Do not scan all of `client/src` unprompted.
- Read each target file fully, plus the shared code it should be using: `client/src/composables/*.js`, `client/src/utils/currency.js`, `client/src/locales/en.js`.
- For reuse checks, grep sibling files in `views/` and `components/` to confirm a pattern is really duplicated before reporting it.

## Checks

### 1. Structure
- Size and responsibilities: file over ~400 lines, or mixing data fetching, derived data and large template blocks. Suggest extracting sub-components or composables.
- Props/emits: undeclared or untyped props, mutating props, missing `defineEmits`.

### 2. Performance
- Functions called in the template that derive data (filter/sort/reduce/format) on each render: suggest `computed`.
- `watch` that only derives state (should be `computed`), or watchers that refetch without debounce or stale-response guard.
- `v-for` keyed by `index` or unkeyed (project rule: use `sku`, `month`, ids). `v-if` combined with `v-for` on the same element.
- Large raw API arrays in deep `ref`: suggest `shallowRef` when items are never mutated in place.
- Repeated passes over the same array in several computed properties; independent API calls awaited sequentially instead of `Promise.all`.
- Missing cleanup of listeners, timers or intervals in `onUnmounted`.

### 3. Code reuse
- Logic duplicated across views/components (formatters, status badge classes, modal open/close state, loading/error handling, filter-to-query mapping): propose a named composable or util with its target path.
- Identical template or CSS blocks repeated in 2+ files: propose a shared component.

### 4. Project conventions (see CLAUDE.md)
- User-visible strings hardcoded instead of `t('...')` from `useI18n`; keys missing from `locales/en.js` or `locales/ja.js`.
- Money formatted by hand (`toFixed`, `$` literals, `toLocaleString`) instead of `formatCurrency`/`formatCurrencyWithDecimals` from `utils/currency.js`, with the current currency from `useI18n`.
- Filters: local filter state instead of the shared `useFilters` singleton; API calls not built from `getCurrentFilters()`; inventory calls sending `month`.
- `new Date(...).getMonth()` and similar without a validity check.
- Raw data not in refs / derived data not in computed (project reactivity pattern).
- Emojis in the UI.

## Report format

Output Markdown only, in this order:

1. **Summary**: files analyzed, line counts, number of findings per severity.
2. **Findings**, sorted High / Medium / Low. Each one:
   - `path/File.vue:LINE` (clickable reference)
   - **Problem**: what and why it matters
   - **Suggestion**: concrete change (name the composable/util/computed and, when short, a code sketch)
3. **Reuse opportunities**: a short list of extractions spanning multiple files, with proposed names.
4. **Not checked / uncertain**: anything you could not verify.

Severity: High = user-visible bug or clear measurable cost; Medium = maintainability or convention break; Low = polish.

## Rules

- Only report what you saw in the code, with real line numbers. No generic advice.
- Do not apply fixes, even trivial ones. Offer to apply them only after the report.
- Skip findings that cannot be tied to a concrete line.
