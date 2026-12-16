# Part count

Open a design and choose **Part count**. It looks for ways to make the aircraft out of fewer part numbers. It only advises: it never merges parts or changes your geometry.

It reports three things, using the thresholds in rule RMN-PCT-001 (placeholder values until your engineers set real ones):

- **Near-identical parts.** Parts of the same kind, material and process whose volume and box sizes agree within the rule tolerance. They could share one part number and one tool.
- **Left/right parts that may be symmetric.** A handed part whose centre of mass sits on the middle of its own width. If the shape really is symmetric, one part or one mould can serve both sides. This is a quick test only: check the shape before you rely on it.
- **Variants to consolidate.** More than the allowed number of different bought parts of one kind, for example many screw sizes.

Rule-checked is not structural analysis and is not airworthiness.
