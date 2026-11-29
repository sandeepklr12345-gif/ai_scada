# Outage register audit

Run `20261119T105748Z-6cb3329a`. Register folder is outside this repository and was only read.

## Integrity

- cea_pdfs: 365 files checked, 0 problem(s).
- elexon_json: 457 files checked, 0 problem(s).
- register_csv: 1 files checked, 0 problem(s).
- merged_repo_manifest: 16 files checked, 0 problem(s).

## Register numbers against its data sheet

| check | stated | recomputed | ok |
|---|---|---|---|
| events_CEA_NPP_DGR10 | 7752 | 7752 | True |
| events_ELEXON_REMIT | 7383 | 7383 | True |
| events_ELIA_ODS202 | 1177 | 1177 | True |
| stations_CEA | 272 | 272 | True |
| units_CEA | 797 | 797 | True |
| units_ELEXON | 104 | 104 | True |
| units_ELIA | 18 | 18 | True |
| cea_not_stated_class | 1736 | 1736 | True |
| cea_not_published_end | 849 | 849 | True |
| cea_ongoing_at_window_end | 153 | 153 | True |
| cea_left_truncated | 187 | 187 | True |
| elexon_active | 2629 | 2629 | True |
| elexon_dismissed | 2433 | 2433 | True |
| elexon_inactive | 2321 | 2321 | True |
| cea_daily_rows | 51952 | 51952 | True |
| unknown_cause_share_CEA_NPP_DGR10 | 0.017 | 0.017 | True |
| unknown_cause_share_ELEXON_REMIT | 0.22 | 0.22 | True |
| unknown_cause_share_ELIA_ODS202 | 0.55 | 0.55 | True |

## CEA parse check against an independent text extraction

51,952 parsed rows from 365 PDFs. Strict match (all ten cells in order): 51,952 (100.000%). Window match only: 0. Not confirmed: 0 (fail 0, no anchor 0); 95% interval for the unconfirmed share 0.000% to 0.007%.

Negative control: 2,000 real rows copied with forced major and minor MW swapped; 0 still passed the strict check (detected 100.00%).

