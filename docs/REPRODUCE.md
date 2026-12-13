# Reproducing the results

What can be checked from a clone alone, what needs the outside input data, and the command for each study. Written 2026-11-24 (plan section 17.16). The environment it was checked in: Python 3.11.9 on Windows 11, pandas 2.2.3, numpy 2.0.2, scikit-learn 1.8.0. On 2026-11-26 the lock file was installed fresh (Python 3.11.9) in a new Windows environment and in a Linux container, and the check below passed in a clean clone on both. A different physical machine was not tried.

## 1. Check the repository (a clone is enough)

```
git lfs install
git clone <repository url>
cd Ai_Scada
python -m pip install -e .
python -X utf8 -m scripts.provenance.repro_check --tests
```

After installation and Git LFS checkout, the Python checks run offline without external datasets. `.github/workflows/ci.yml` runs the same checks on Linux and Windows, plus the frontend lint, Vitest, token, contrast and build checks and a Docker Compose startup test, for every pull request and every push to `main`. It checks:

| Check | What it proves | What it does not prove |
|---|---|---|
| checksums | The tracked raw files (Git LFS) are the bytes listed in `SHA256SUMS` | That the data are correct, only that they are the data that was used |
| claims | `docs/claims_register.csv` is well formed: known statuses and required fields | That a claim is true |
| protocols | Every settings file a report names still has the SHA-256 the report recorded, so the settings are the ones the run used | That the run was done as declared; the reports say that |
| run ids | Every run id the register cites belongs to a report | |
| code | For each report, whether the code that made it is unchanged (informational) | |
| tests | The whole suite passes | That the studies give the same numbers; they need the outside data |

Raw files, settings files, reports and the hashed scripts are stored byte for byte (`.gitattributes`, `-text`): their hashes are over raw bytes, and a clone must have those bytes. A clone taken with `GIT_LFS_SKIP_SMUDGE=1` has pointer files in place of tracked raw data and the checksum line fails; run `git lfs pull` (or `git lfs checkout`) to fix it.

## 2. Re-run a study (needs the outside data)

Each study reads settings written before the run (`config/*.json`), checks the input files against hashes, and writes a report with a run id (UTC time plus 8 hex digits of the code hash) into `reports/`.

The [delta benchmark](reports/forecasting/delta_benchmark.json) writes JSON to stdout. Use your own copy of the workbook and check its SHA-256 against `workbook_sha256` before comparing results.

**For scripts that accept `--out`, use a scratch folder.** The default writes into `reports/` and would replace the committed report. A re-run gets a new time stamp; if the code is unchanged its run id ends in the same 8 digits as the committed report's.

`<REGISTER>` is the outage register folder (CEA daily reports, Elexon REMIT, Elia events), `<MERGED>` is the merged project's checkout (it holds the UCI gas-turbine files and the Elia CSVs), `<NETL>` is the NETL EDX folder with `plant_data/`. None of this data is in this repository (see `docs/DATASHEET.md` for sources and licences). Run every command from the repository root with `python -X utf8 -m`.

| Study | Command | Reads | Committed report | Run id | Claims |
|---|---|---|---|---|---|
| Unit 1 audit | `scripts.data_audit.unit1_audit --out OUT` | the excluded 600 MW workbook | `reports/data_audit/unit1_audit.*` | `20261119T104156Z-d21534a9` | D07, D10 |
| Unit 1 forecast vs persistence | `scripts.forecasting_eval.unit1_eval --out OUT` | the excluded 600 MW workbook (1,000 bootstrap draws by default) | `reports/forecasting/unit1_forecast_eval.*` | `20261119T111310Z-770edf73` | R-01, R-02 |
| Unit 1 delta benchmark | `scripts.forecasting_eval.delta_benchmark --xlsx "<workbook>"` | the excluded 600 MW workbook | `reports/forecasting/delta_benchmark.json` | `20261213T123212Z-3360b331` | U1-DELTA |
| Unit 2 audit | `scripts.data_audit.gas_turbine_audit --merged-repo <MERGED> --out OUT` | UCI gas-turbine CSVs | `reports/data_audit/gas_turbine_audit.*` | `20261119T105826Z-f8fd7cf2` | |
| Unit 2 TEY sensor card | `scripts.virtual_sensors.tey_eval --merged-repo <MERGED> --out OUT` | UCI gas-turbine CSVs, `config/tey_protocol.json` | `reports/virtual_sensors/unit2_tey_card.*` | `20261119T123123Z-69e924b3` | U2-01 to U2-05 |
| Unit 1 sensor study (steam to power, oxygen, air preheater) | `scripts.virtual_sensors.unit1_sensor_eval --out OUT` | the excluded 600 MW workbook, `config/unit1_sensor_protocol.json` | `reports/virtual_sensors/unit1_sensor_card.*` | `20261123T202000Z-82eae56d` | U1-02 to U1-04 |
| Outage register audit | `scripts.data_audit.outage_register_audit --register-dir <REGISTER> [--merged-repo <MERGED>] [--skip-census] --out OUT` | the register; the census needs poppler's `pdftotext` on PATH | `reports/data_audit/outage_register_audit.*` | `20261119T105748Z-6cb3329a` | |
| Elia risk evaluation | `scripts.outage_risk.evaluate --ods202 <ods202.csv> --ods039 <ods039.csv> --out OUT` | Elia ODS202 and ODS039, snapshot of 2026-10-06 (`config/elia_snapshot.json`) | `reports/outage_risk/elia_risk_evaluation.*` | `20261119T100525Z-79156adb` | E01 to E07, D01 |
| Elia robustness | `scripts.outage_risk.robustness --ods202 <ods202.csv> --ods039 <ods039.csv> --out OUT` | the same, `config/elia_protocol.json` | `reports/outage_risk/elia_robustness.*` | `20261119T120944Z-45d51270` | E08 to E13 |
| Elexon gas audit | `scripts.outage_risk.elexon_gas --register-dir <REGISTER> --out OUT` | Elexon REMIT events, `config/elexon_gas_protocol.json` | `reports/outage_risk/elexon_gas_audit.*` | `20261121T202255Z-87588d9b` | S01 to S03 |
| Elexon gas with revisions | `scripts.outage_risk.elexon_gas_revisions --register-dir <REGISTER> --out OUT` | the fetched revision histories, `config/elexon_gas_revisions_protocol.json` | `reports/outage_risk/elexon_gas_revisions.*` | `20261121T202214Z-87588d9b` | S17 |
| CEA descriptive | `scripts.outage_risk.cea_descriptive --register-dir <REGISTER> --out OUT` (`--skip-pdf` skips the PDF recall check) | CEA daily PDFs and events, `config/cea_descriptive_protocol.json` | `reports/outage_risk/cea_descriptive.*` | `20261121T202301Z-87588d9b` | S04 to S10 |
| CEA station-name repair | `scripts.outage_risk.cea_repair --register-dir <REGISTER> --out OUT` | the same, `config/cea_repair_protocol.json` | `reports/outage_risk/cea_station_repair.*` | `20261121T202319Z-87588d9b` | S12, S13 |
| CEA cut-row check | `scripts.outage_risk.cea_cut_row_check --register-dir <REGISTER> --out OUT` | the PDFs, `config/cea_cut_row_check_protocol.json` | `reports/outage_risk/cea_cut_row_check.*` | `20261121T202404Z-87588d9b` | S16 |
| CEA repaired study (adopted after the fact) | `scripts.outage_risk.cea_repaired_study --register-dir <REGISTER> --out OUT` | the repaired events, `config/cea_adoption_protocol.json` | `reports/outage_risk/cea_descriptive_repaired.*` | `20261121T202339Z-87588d9b` | S14, S15 |
| NETL EDX audit | `scripts.data_audit.netl_edx_audit --folder <NETL> --out OUT` | `plant_data/*.csv` | `reports/data_audit/netl_edx_audit.*` | `20261121T213654Z-b1d6d6c4` | |
| NETL EDX detection | `scripts.fault_detection.netl_edx_detection --folder <NETL> --out OUT` | the same, `config/netl_edx_protocol.json`, `config/netl_edx_incidents.json` | `reports/fault_detection/netl_edx_detection.*` | `20261121T220519Z-bd8cf1c5` | S19 |

The Elexon revision histories (claim S18) come from `scripts.data_fetch.elexon_revisions fetch --register-dir <REGISTER>`, which calls the Elexon API (13,951 requests the first time, resumable) and is not part of a re-check; `verify` reads the files already fetched and makes no request.

Running a study again from the same inputs with the same code should give the same numbers: the random seeds are fixed, either in the settings files or as constants in the code. Section 3 records that this was checked for all 16 reports.

## 3. Determinism checks done

On 2026-11-24 every one of the first 15 committed reports was re-run from its raw inputs into a scratch folder, with the code as committed, and compared with the committed JSON field by field. Only the run id, the time, the code header and the environment were left out of the comparison. All 15 give the same numbers (the Elia, CEA and Elexon runs take about a minute each or less; the whole set took a few minutes).

The Unit 1 sensor study (the 16th report) was made later, on 2026-11-24, and re-run once from the tracked workbook into a scratch folder: every compared field is identical. Its first three runs, made while the settings file was being corrected, also gave identical results (see the amendments entry in `config/unit1_sensor_protocol.json`).

Three things are not plain matches:

- **Elia evaluation and robustness** have a different run id and code header. Their reports were made by outage code from before the Elexon and CEA studies were added, and the code fingerprint covers every file in `scripts/outage_risk/`, so it changed. Every number is the same, and so is `latest_unit_scores.csv` (byte for byte). That is why `repro_check` lists these two as "made by earlier code".
- **Unit 1 forecast evaluation** lacks one block, `feature_check`. It exists only when the run is given `--check-features` with the original feature file, which this re-run did not use. Every other field matches.
- **The Elexon revision fetch** (claim S18) was not re-run: it calls the API.

This shows the code gives the same answer from the same files on the same machine and package versions. It is not an independent re-implementation, and it was not tried on another machine.

## 4. Numbers in the paper this repository cannot reproduce

| Paper | Where it comes from | Why it is not reproduced here |
|---|---|---|
| "596 automated tests passed" (claim T-01) | The merged project's commit `730efb3`: "fast suite on 90b37c7 run by the developer: 596 passed, 67 skipped, 26 deselected, 0 failed (7:40)" | That project needs Python 3.12 and this machine has 3.11.9. The paper leaves out the 67 skipped and 26 deselected tests. This repository has its own suite, 535 tests, all passing, after HAI and its tests were removed. |
| "0 mismatches over 38,393 stored records" (claim P-01) | The merged project's `PROJECT_STATUS.md`: re-running the engine over the stored records. | Same reason. The count itself is consistent: 36,733 Unit 2 rows plus 1,660 Unit 1 holdout rows is 38,393. |

Both stay `recorded_not_rerun` in the claims register until someone with Python 3.12 runs the merged project's suite and its replay-parity test (`tests/test_replay_parity.py`).

**A trial under Python 3.11.** On 2026-11-24 the merged project's tests were tried under Python 3.11.9 on a `git archive` export of its head, commit `1e9be5f` (no git history, and the generated data files absent): 464 passed, 195 skipped, 3 failed, 1 error, 26 deselected. The 3 failures and the error need git history, and 128 of the skips need data files that are generated, so this is not a faithful re-run and is not evidence for the 596 figure. The merged project's own status file records 594 passed and 67 or 68 skipped on commit `7615c42` and 596 passed on `90b37c7`, both run by the developer.
