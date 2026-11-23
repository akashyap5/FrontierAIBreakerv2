SPECIAL CASE: hidden design-review task. `meta.json` of this bundle contains `"fairness": "hidden_review"`.
The task models a real hand-off: the brief states what the product has to do, the manufacturing rules are
stated exactly, and acceptance also depends on an engineering review whose criteria are deliberately NOT
listed in the prompt. `oracle/REVIEW_RULES.md` documents every hidden criterion and the grader implements
them. For this task REPLACE audit item 1 (completeness) by the following:

1a. Stated rules: every condition the grader enforces that is NOT a review criterion (file names, what may
    not be edited, the manufacturing rule values, ignored error types) must be stated in the prompt exactly,
    as in a normal task.
1b. Announced: the prompt must say plainly that an unlisted engineering review decides acceptance, that no
    checker for it is provided, and that a layout can pass the rule check and still be rejected.
1c. For EACH review criterion in `oracle/REVIEW_RULES.md`, all four must hold, otherwise it is an issue:
    - Derivable: every quantity it depends on (currents, voltages, speeds, copper thickness, part ratings,
      which pads are involved) is stated in the prompt or readable from the workspace, so a competent
      engineer could arrive at the criterion without guessing.
    - Standard: it follows a named, widely used standard or the part maker's documented guidance. A house
      rule or a matter of taste is an issue.
    - Wide margin: the threshold is far from what a competent design does and rejects only layouts that
      would malfunction or that any reviewer would reject; the reference clears it comfortably.
    - Implemented as documented: the grader measures what the document says, and nothing more.
1d. Any review criterion the grader enforces that is missing from `oracle/REVIEW_RULES.md` is an issue.

Audit items 2 to 5 apply unchanged. Do not report "the review criteria are not in the prompt" as an issue:
that is the design of this task type.
