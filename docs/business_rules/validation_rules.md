# Validation rules

Every rejected record lands in `quarantine.rejected_record` with one of these rule names.
Nothing is silently dropped: each data row is either accepted or rejected.

Rules are checked in this order, and a row is rejected by the first rule it fails.

## File level: the whole file is rejected

| Rule | Meaning |
| --- | --- |
| `empty_file` | The file has no header row. |
| `invalid_encoding` | The file is neither UTF-8 nor Windows-1252. |
| `unknown_format` | The header matches no known statement format. |
| `no_rows` | The file has a header but no data rows. |
| `rejection_rate_exceeded` | More than 20% of rows were rejected; the file is probably a format we misread. |

## Row level: reading values (`ingestion/extractors/formats.py`)

| Rule | Meaning |
| --- | --- |
| `wrong_column_count` | The line can't be split into the format's columns. Stored as `raw_line`. |
| `invalid_date` | A date doesn't match the format's date pattern. |
| `missing_amount` | No amount (FNB-style), or neither Debit nor Credit (Capitec-style). |
| `ambiguous_amount` | Both Debit and Credit are filled. |
| `invalid_amount` | An amount isn't a valid number with at most two decimals. |
| `unexpected_sign` | A Debit or Credit column holds a negative number. |
| `invalid_balance` | The balance isn't a valid number. |

## Row level: business rules (`ingestion/validators/statement_rules.py`)

| Rule | Meaning |
| --- | --- |
| `missing_description` | The description is empty. |
| `posted_before_transaction` | The transaction date is after the posting date. |
| `date_out_of_range` | A date is before 2000-01-01 or more than one day in the future. |
| `amount_out_of_range` | An amount is larger than R10 million. |

## Row level: the balance chain

| Rule | Meaning |
| --- | --- |
| `duplicate_line` | Identical to the row above and the balance doesn't move. A genuine repeat purchase moves the balance, so it is kept. |
| `balance_break` | Previous balance + amount doesn't equal this row's balance. |

After any rejection except `duplicate_line`, the chain restarts at the next good row, so one bad
row never causes a cascade of false `balance_break` rejections.