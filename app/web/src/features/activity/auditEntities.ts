/** Every `entity_type` the backend writes to the audit log. The Entity column offers these as
 *  its filter's choices: the filter runs on the server over every row, so its choices cannot
 *  come from the fifty rows on the current page. */
export const AUDIT_ENTITIES = [
  "account",
  "buyer",
  "seller",
  "vault",
  "import",
  "task",
  "run",
  "offer",
  "sale",
  "proxy",
] as const;
