# Change Log: Original Manuscript → Revised Manuscript

**Original:** `ongoing rp (5).docx`
**Revised:** `paper_revised.tex` (IEEE two-column conference format, compile with `pdflatex`)

This document lists every change made between the two versions, grouped by type, with the
reason for each. It is intended so any co-author can review, accept, or reverse a change
individually.

---

## Part 0 — Read this first: placeholders

The revised paper contains **red placeholders** written as `\needsdata{...}`. These mark
places where the honest revision requires a real experimental number that was **not
available in the original manuscript**, and which I deliberately did **not invent**.

Search `paper_revised.tex` for `needsdata` and fill each one before submission. They are:

| # | Location | What is needed |
|---|----------|----------------|
| 1 | Table I (new) | Total **number of distinct seizure events** across the 7 patients |
| 2 | Table I (new) | Per-patient: seizure events, seizure windows, total windows |
| 3 | Sec. 4.2 | Same distinct-event count (reused in prose) |
| 4 | Table V (new) | EEGNet baseline: **macro F1** and **seizure recall** |
| 5 | Table V (new) | EEGNet baseline **provenance** — did you retrain it yourself, or take it from literature? |
| 6 | Fig. 3 / Sec. 4.6 | An actual explainability figure + short discussion |

Once every placeholder is filled, either delete the `\needsdata` macro definition or leave
it — it only renders text in red.

---

## Part 1 — Substantive changes (the important ones)

These are the changes that alter what the paper *claims*, as opposed to how it is formatted.
They exist because the original manuscript claimed more than the experiment supports.

### 1.1 Evaluation protocol is now stated explicitly as within-patient

**Original (Sec. 3.3):** *"Windows from the same recording session stay in the same split,
so there's no patient-level leakage."*

**Revised (Sec. 3.3):** added a paragraph headed *"Important caveat"* stating plainly that
all seven patients appear in training, validation, **and** test (via different sessions),
so this is a **within-patient, cross-session** evaluation — it measures detection in
patients the model has already been calibrated on, **not** generalisation to unseen patients.

**Why:** The original sentence was technically true but misleading. Session-level grouping
prevents *window-overlap* leakage; it does **not** prevent *patient-level* leakage. A reviewer
will read the original sentence as an attempt to imply cross-patient validity. This was the
single most attackable point in the paper. The revision turns it from a liability into an
explicit, defensible scope statement.

**Propagated to:** Abstract, Introduction (contribution 4 + new closing paragraph),
Sec. 3.3, Sec. 4.4, Table V caption, Sec. 5.

### 1.2 The "sample size is sufficient" argument was removed and replaced

**Original (Sec. 4.2):** *"the samples to parameters ratio of 239,497 ÷ 298,017 ≈ 0.80 is
comparable to established deep learning benchmarks, confirming the dataset is sufficiently
large for the model's complexity."*

**Revised (Sec. 4.2):** removed the "confirms sufficient" claim. Replaced with an honest
statement that (a) a ratio below 1.0 argues *against* sufficiency rather than for it, (b)
75% window overlap makes the 239,497 windows highly correlated and therefore not independent
samples, and (c) the minority class derives from only N distinct seizure events. Explicitly
warns the reader not to read the ratio as evidence of sufficiency.

**Why:** The original framing was backwards — a ratio of 0.80 samples per parameter is low,
and presenting it as reassuring would not survive review. Overlapping windows are near-duplicates;
treating them as independent data is a well-known error in this subfield. See also the new
Table I, which reports the honest event-level denominator.

### 1.3 The train/validation gap is no longer used to prove generalisation

**Original (Sec. 4.2 and Conclusion):** *"The train val F1 gap of 0.1049 ... confirms that the
model generalizes rather than memorizes."*

**Revised:** the gap is still reported, but explicitly scoped: it shows the model is not badly
overfitting *within these patients*. The revised text states that regularisation is what keeps
the within-patient gap small, and that it says **nothing** about cross-patient generalisation.

**Why:** A small train/val gap on a within-patient split cannot demonstrate generalisation to
new patients — the test patients were seen in training. The original conclusion drew a
cross-patient conclusion from within-patient evidence.

### 1.4 The false-positive contradiction was fixed

**Original (Sec. 4.4):** *"The normal class achieves perfect precision and recall, confirming
the model does not generate false positives on normal recordings."*

**Revised (Sec. 4.4):** explains that the 1.00 values are **rounded** at 1.33% prevalence, and
that a seizure precision of 0.86 *necessarily* means some normal windows are predicted as
seizures (those are the false positives). The paper now explicitly states it does **not** claim
zero false positives. Table IV caption was amended to match.

**Why:** The original sentence directly contradicted the paper's own reported 14% false-alarm
rate. Seizure precision 0.86 means, by definition, 14% of predicted-seizure windows are wrong.
This was a factual self-contradiction.

### 1.5 Table IV (comparison) was rebuilt and de-risked

Changes:
- **EEGNet row:** now requires full metrics (macro F1 and seizure recall were previously `_`)
  and explicit provenance. The claim of a "38 point seizure F1 improvement" was rewritten to
  describe an improvement "under identical conditions", pending confirmation that EEGNet was in
  fact retrained on your exact subset and split.
- **Zhu & Wang row:** now marked with a `†` and the caption states it is a **different dataset
  (TUSZ)** under a **cross-patient** protocol, included for context only, and **not a controlled
  comparison**.
- **Removed entirely:** the *"298K parameter model is approximately 84 times smaller than
  ResNet-50"* sentence.

**Why:** (a) An underspecified baseline with missing metrics is not a reproducible comparison
and inflates the headline improvement. (b) Placing a within-patient CHB-MIT number beside a
cross-patient TUSZ number invites the reader to compare them as equivalent — they are not.
(c) ResNet-50 is not an EEG seizure model; the comparison is padding and adds no information.

### 1.6 The explainability contribution is no longer overclaimed

**Original (Sec. 4.6):** described the two visualisations and concluded they *"convert the model
from a black box classifier into a transparent, clinician verifiable diagnostic support tool."*

**Revised (Sec. 4.6):** the mechanism is described as before, but the claims are scoped: the
outputs are a **qualitative** aid; no clinician-agreement study has been run; no
faithfulness/sanity check of the (gradient-based) saliency maps has been run; quantitative
validation is future work. A figure with a concrete example was added (placeholder).

**Why:** Explainability was contribution #3, but was only *described*, never *evaluated*. Stating
that it "converts the model into a transparent tool" asserts a validated result that does not
exist yet. Gradient saliency specifically is known to be fragile under sanity checks, so a
reviewer may probe this.

### 1.7 New limitations section

The original conclusion mentioned the 7-patient scope in one sentence. The revision adds an
explicit, bulleted **Limitations** subsection (Sec. 5) covering: within-patient evaluation,
correlated samples, the cross-dataset comparison, unvalidated explainability, and population/
montage scope — plus an expanded future-work list that now includes cross-patient
leave-patients-out evaluation and event-based metrics (sensitivity, false alarms per hour).

**Why:** Scoping limitations plainly is what makes the rest of the paper credible. It also
pre-empts the most likely reviewer objections rather than leaving them to be discovered.

---

## Part 2 — Factual corrections

Errors verified against `model.py` and against the paper's own arithmetic.

| # | Location | Original | Corrected | Basis |
|---|----------|----------|-----------|-------|
| 1 | Sec. 3.4 | Seizure sampling weight *"roughly 105 (the normal to seizure ratio)"* | **≈74** | Actual ratio = 236,301 / 3,196 = 73.94. 105 is not the ratio. |
| 2 | Table I, Branch 3 | Temporal Conv padding `(0,512)` | `(0,1024)` | Code computes `kernel_size//2` = 2048/2 = **1024**. |
| 3 | Table I, Branch 1 | After temporal conv: `(B,32,1,1024)` | `(B,32,23,1024)` | The temporal conv preserves the 23-channel axis; only the *spatial* conv collapses 23→1. |
| 4 | Table I, Branch 2 | Temporal conv stage shown as `(B,32,23,1024)` but BN+GELU as `(B,32,1,1024)` | both `(B,32,23,1024)` | Same as above — shapes were swapped mid-branch. |
| 5 | Table I, Branch 3 | Same shape inconsistency | both `(B,32,23,1024)` | Same as above. |
| 6 | Table I, output row | Lists a **Sigmoid** layer in the architecture | Sigmoid removed; noted as applied *outside* the network | `model.py` returns raw logits (`x.squeeze(1)`); the loss is `BCEWithLogitsLoss`. |
| 7 | Table I | `Batch 2`, `Batch 3` | `Branch 2`, `Branch 3` | Typo — these are parallel branches, not sequential batches. |
| 8 | Table I | `TransformerEncoderr` | `Transformer encoder` | Typo. |
| 9 | Table I | `Postional Encoding` | `Positional encoding` | Typo. |
| 10 | Table I | `P = 0,4` (comma) | `p = 0.4` | Typo. |
| 11 | Table I | `d_ff` vs `dim_ff` used interchangeably | `dim_ff` consistently (with `d_model` for the model dim) | Consistency. |
| 12 | Sec. 4.4 | `\naive classifier` (stray backslash) | `naive classifier` | Typo / LaTeX artifact. |
| 13 | Sec. 4.1 | Loss function not stated | `BCEWithLogitsLoss` added | Matches the logit-output architecture. |

**Verified correct (no change needed):**
- **Total trainable parameters = 298,017.** Confirmed by instantiating `CNNTransformer()` and
  counting: exact match. The paper now says "verified by direct parameter count".
- **Kernel sizes 512 / 1024 / 2048 → 2 s / 4 s / 8 s** at 256 Hz. Confirmed exact.
- Threshold sweep values (Table II), test-set classification values (Table IV), and the
  70/15/15 split counts all reproduce arithmetically.

---

## Part 3 — Flagged but NOT changed (please verify yourself)

These are internal inconsistencies in the original numbers that I did **not** silently alter,
because doing so would mean inventing data. Please check them against your logs:

1. **Macro-average precision and recall (Table IV).** The reported macro row is
   precision 0.93 / recall 0.97 / F1 0.95. The F1 of 0.95 is the correct mean of
   (1.00, 0.90). However, the unweighted mean of the class **precisions** is
   (1.00 + 0.86)/2 = **0.93** ✓, but the mean of the class **recalls** is
   (1.00 + 0.94)/2 = **0.97** ✓ — so these are consistent. **Not an error**, listed here only
   because it is worth a second look.

2. **Weighted-average row reports 1.00 / 1.00 / 1.00.** At 1.33% prevalence the weighted
   average is dominated by the Normal class and rounds to 1.00, so this is plausible — but
   consider reporting it to more decimal places, since 1.00 for all three metrics reads as
   suspicious and invites reviewer scrutiny.

3. **The EEGNet "F1: 0.52" baseline.** The original gives no source, no macro F1, and no recall.
   I have left the number in place but marked the row as needing full metrics and provenance.
   If it came from literature rather than your own retraining, the "identical evaluation
   conditions" claim in the original text is not supportable and must be dropped.

---

## Part 4 — Formatting and structural changes

| Change | Detail |
|--------|--------|
| **Format** | Converted to **IEEEtran two-column conference** LaTeX, as requested. Single-column Word → two-column IEEE layout. |
| **Compilation** | `pdflatex paper_revised.tex` (run twice for `\ref` cross-references to resolve). |
| **Keywords** | Added `\begin{IEEEkeywords}` block (was a plain "Keywords:" line). |
| **Citations** | Converted numeric `[1]`–`[11]` into `\cite{}` with a `thebibliography` block, so numbering is automatic and cross-references survive edits. |
| **Cross-references** | Added `\label`/`\ref` for sections and all tables, so "Table III" etc. can no longer drift out of sync. |
| **Tables** | Rule-based `booktabs` tables; the architecture table (Table I) was restructured into a compact 3-column layout that fits a single column. The threshold row for 0.45 is bolded. |
| **New table** | Table I: per-patient seizure **event** counts (placeholders) — the honest denominator for the minority class. |
| **Figure** | Fig. 3: explainability example (placeholder; `\includegraphics` line commented out, ready to uncomment). |
| **Typo pass** | "patter ns", "the event", spacing, and British/American spelling harmonised to British English (generalisation, normalisation, etc.) to match the manuscript's existing usage. |
| **Reference list** | Re-formatted to IEEE style; content unchanged, same 11 references in the same order. |

---

## Part 5 — What was NOT changed

To be explicit, the following were left as-is because they are sound:

- The three-branch architecture description, kernel sizes, channel counts, dropout rates,
  transformer configuration — all verified against `model.py`.
- The dataset choice rationale (Sec. 3.1) and the preprocessing stage descriptions (Sec. 3.2).
- The threshold-selection methodology: chosen on validation, reported on test. This is correct
  practice and was preserved.
- All reported metric values. Nothing was retouched to look better or worse.
- The related-work section content and all 11 references.
- The decision to omit accuracy from the results (correct given 1.33% prevalence) — the
  justification was kept and slightly tightened.

---

## Summary of what changed in the paper's message

**Before:** "We achieve 0.95 macro F1 / 0.90 seizure F1, beating EEGNet by 38 points and
performing near the state of the art, with explainability that makes the model transparent."

**After:** "Under a within-patient protocol, we achieve 0.95 macro F1 / 0.90 seizure F1 with
298K parameters, beating an EEGNet baseline evaluated under identical conditions. This
demonstrates within-patient detection, not cross-patient generalisation, which remains future
work. The explainability module is a qualitative decision-support aid pending clinician
validation."

The architecture and engineering are unchanged and remain the paper's strength. Only the
*claims* were brought in line with what the experiment actually demonstrates.
